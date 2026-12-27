"""Gateway de pagamento por academia.

Cada academia cobra a mensalidade do aluno na propria conta do
gateway (Mercado Pago primeiro); o dinheiro cai na academia e a
assinatura SaaS do sistema segue na conta da Gestao Way, separada.
Sem configuracao propria (ou antes da migration 0019), vale a
credencial global do ambiente -- comportamento provado de hoje,
rotulado como legado na tela financeira.

Metodos: Pix manual funciona; Pix Automatico, cartao recorrente,
boleto hibrido, cartao parcelado e baixa manual sao flags de fase
seguinte. Desligado (ou ligado sem integracao aprovada) recusa com
mensagem honesta, nunca finge cobrar. Cartao nunca e guardado no
WayGym: tokenizacao fica no gateway.
"""

import logging

from django.conf import settings
from django.db import DatabaseError

from ..core.servicos import ErroDominio

logger = logging.getLogger(__name__)

METODOS = (
    ("pix_manual", "Pix manual", True,
     "QR Pix gerado na hora, como já funciona hoje."),
    ("pix_automatico", "Pix Automático", False,
     "Débito recorrente autorizado no banco do aluno."),
    ("cartao_recorrente", "Cartão recorrente", False,
     "Mensalidade no cartão, cobrada todo mês."),
    ("boleto_hibrido", "Boleto híbrido", False,
     "Boleto com QR Pix para pagar do jeito que preferir."),
    ("cartao_parcelado", "Cartão parcelado", False,
     "Plano longo parcelado no cartão de crédito."),
    ("baixa_manual", "Baixa manual", False,
     "Recebimento fora do sistema registrado na recepção."),
)
METODOS_IMPLEMENTADOS = frozenset(
    nome for nome, _r, ok, _d in METODOS if ok)


def _config(academia_id):
    if not academia_id:
        return None
    try:
        from ...models_plataforma import GatewayAcademia
        return (GatewayAcademia.objects.using("erp")
                .filter(academia_id=academia_id).first())
    except DatabaseError:
        # Pre-0019: tabela ainda nao existe; fluxo legado segue.
        return None
    except Exception:
        logger.exception("Falha ao ler gateway da academia %s",
                         academia_id)
        return None


def _decifrar(valor):
    if not valor:
        return ""
    try:
        from ..plataforma.dois_fatores import decifrar_segredo
        return decifrar_segredo(valor) or ""
    except Exception:
        logger.exception("Falha ao decifrar credencial do gateway")
        return ""


def credenciais(academia_id):
    """(access_token, webhook_secret, origem) da academia.

    origem 'academia' quando a conta e dela; 'legado' quando cai
    na credencial global do ambiente.
    """
    config = _config(academia_id)
    if config is not None and config.configurado:
        token = _decifrar(config.access_token_cifrado)
        if token:
            return (token,
                    _decifrar(config.webhook_secret_cifrado),
                    "academia")
    return (settings.MERCADO_PAGO_ACCESS_TOKEN,
            settings.MERCADO_PAGO_WEBHOOK_SECRET, "legado")


def sdk_da_academia(academia_id):
    token, _segredo, origem = credenciais(academia_id)
    if origem == "legado":
        from ..core import base
        return base.sdk
    import mercadopago
    return mercadopago.SDK(token)


def metodo_ativo(academia_id, metodo):
    config = _config(academia_id)
    if config is None:
        return metodo == "pix_manual"
    return bool(getattr(config, metodo, False))


def exigir_metodo(academia_id, metodo):
    rotulo = next((r for n, r, _ok, _d in METODOS if n == metodo),
                  metodo)
    if metodo not in METODOS_IMPLEMENTADOS:
        raise ErroDominio(
            f"{rotulo} ainda não está disponível nesta academia. "
            "É uma fase seguinte do WayGym; fale com a "
            "administração para pagar a mensalidade.", status=403)
    if not metodo_ativo(academia_id, metodo):
        raise ErroDominio(
            f"{rotulo} está desativado nesta academia. "
            "Fale com a administração para pagar a mensalidade.",
            status=403)


def segredos_webhook():
    """Segredos aceitos no webhook: global + academias configuradas.

    O webhook chega sem dizer a academia; a assinatura confere
    contra qualquer segredo conhecido e a consulta ao provedor
    usa a conta da academia dona do pagamento.
    """
    segredos = []
    if settings.MERCADO_PAGO_WEBHOOK_SECRET:
        segredos.append(settings.MERCADO_PAGO_WEBHOOK_SECRET)
    try:
        from ...models_plataforma import GatewayAcademia
        for config in (GatewayAcademia.objects.using("erp")
                       .exclude(webhook_secret_cifrado="")
                       .only("webhook_secret_cifrado")[:200]):
            segredo = _decifrar(config.webhook_secret_cifrado)
            if segredo and segredo not in segredos:
                segredos.append(segredo)
    except Exception:
        # Pre-0019/sem alias: so o segredo global vale.
        pass
    return segredos


def resumo_para_admin(academia_id):
    config = _config(academia_id)
    _token, _segredo, origem = credenciais(academia_id)
    return {
        "gateway": config.gateway if config else "mercadopago",
        "ambiente": config.ambiente if config else "teste",
        "configurado": bool(config and config.configurado),
        "origem": origem,
        "public_key": config.public_key if config else "",
        "metodos": [
            {"nome": nome, "rotulo": rotulo,
             "implementado": ok, "descricao": descricao,
             "ativo": metodo_ativo(academia_id, nome)}
            for nome, rotulo, ok, descricao in METODOS],
    }


def salvar_configuracao(academia, dados, ator=None):
    """Grava gateway/metodos; segredo vazio mantem o atual."""
    from ..plataforma.dois_fatores import cifrar_segredo
    from ...models_plataforma import GatewayAcademia

    config, _criada = GatewayAcademia.objects.using("erp") \
        .get_or_create(academia=academia)
    config.gateway = dados.get("gateway") or "mercadopago"
    config.ambiente = dados.get("ambiente") or "teste"
    config.public_key = (dados.get("public_key") or "").strip()
    token = (dados.get("access_token") or "").strip()
    if token:
        config.access_token_cifrado = cifrar_segredo(token)
    segredo = (dados.get("webhook_secret") or "").strip()
    if segredo:
        config.webhook_secret_cifrado = cifrar_segredo(segredo)
    for nome, _r, _ok, _d in METODOS:
        setattr(config, nome, bool(dados.get(nome)))
    config.atualizado_por = ator
    config.save(using="erp")
    return config
