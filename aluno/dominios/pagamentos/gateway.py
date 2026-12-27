"""Gateway de pagamento por academia.

Cada academia cobra a mensalidade do aluno na propria conta do
gateway (Mercado Pago primeiro); o dinheiro cai na academia e a
assinatura SaaS do sistema segue na conta da Gestao Way, separada.
Sem configuracao propria (ou antes da migration 0019), vale a
credencial global do ambiente -- comportamento provado de hoje,
rotulado como legado na tela financeira.

Metodos implementados: Pix manual, Pix Automatico (API Pix do
Banco Central no PSP da academia -- o Mercado Pago nao oferece
em Assinaturas), cartao recorrente (preapproval), boleto hibrido
(boleto + QR Pix da mesma cobranca), cartao parcelado e baixa
manual. Metodo so cobra com a flag ligada E a conta da academia
conectada; desligado/sem conta recusa com mensagem honesta.
Cartao nunca e guardado no WayGym: tokenizacao fica no gateway.
"""

import logging

from django.conf import settings
from django.db import DatabaseError

from ..core.servicos import ErroDominio

logger = logging.getLogger(__name__)

METODOS = (
    ("pix_manual", "Pix manual", True,
     "QR Pix gerado na hora, como já funciona hoje."),
    ("pix_automatico", "Pix Automático", True,
     "Débito recorrente autorizado no banco do aluno."),
    ("cartao_recorrente", "Cartão recorrente", True,
     "Mensalidade no cartão, cobrada todo mês."),
    ("boleto_hibrido", "Boleto híbrido", True,
     "Boleto com QR Pix para pagar do jeito que preferir."),
    ("cartao_parcelado", "Cartão parcelado", True,
     "Plano longo parcelado no cartão de crédito."),
    ("baixa_manual", "Baixa manual", True,
     "Recebimento fora do sistema registrado na recepção."),
)
METODOS_IMPLEMENTADOS = frozenset(
    nome for nome, _r, ok, _d in METODOS if ok)


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def _config(academia_id):
    if not academia_id:
        return None
    try:
        from ...models_plataforma import GatewayAcademia
        return (GatewayAcademia.objects.using(_alias())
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


def conta_conectada(academia_id):
    _token, _segredo, origem = credenciais(academia_id)
    return origem == "academia"


def pix_automatico_configurado(academia_id):
    config = _config(academia_id)
    return bool(config and config.pix_automatico_psp_url
                and config.pix_automatico_chave
                and config.pix_automatico_token_cifrado)


def exigir_metodo(academia_id, metodo):
    rotulo = next((r for n, r, _ok, _d in METODOS if n == metodo),
                  metodo)
    if metodo not in METODOS_IMPLEMENTADOS:
        raise ErroDominio(
            f"{rotulo} ainda não está disponível nesta academia. "
            "Fale com a administração para pagar a mensalidade.",
            status=403)
    if not metodo_ativo(academia_id, metodo):
        raise ErroDominio(
            f"{rotulo} está desativado nesta academia. "
            "Fale com a administração para pagar a mensalidade.",
            status=403)
    # Metodo novo so cobra na conta da propria academia: nunca
    # na credencial global legada (dinheiro no lugar errado).
    if metodo == "pix_automatico":
        if not pix_automatico_configurado(academia_id):
            raise ErroDominio(
                "Pix Automático aguarda a academia conectar o "
                "PSP dela em Financeiro. Fale com a administração "
                "para pagar a mensalidade.", status=403)
    elif metodo != "pix_manual" and not conta_conectada(academia_id):
        raise ErroDominio(
            f"{rotulo} aguarda a academia conectar a conta dela "
            "em Financeiro. Fale com a administração para pagar "
            "a mensalidade.", status=403)


def cliente_mercadopago(academia_id, transporte=None):
    from .metodos import MercadoPagoCliente
    token, _segredo, _origem = credenciais(academia_id)
    return MercadoPagoCliente(token, transporte=transporte)


def cliente_pix_automatico(academia_id, transporte=None):
    from .metodos import PixAutomaticoCliente
    config = _config(academia_id)
    return PixAutomaticoCliente(
        config.pix_automatico_psp_url,
        _decifrar(config.pix_automatico_token_cifrado),
        transporte=transporte), config.pix_automatico_chave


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
        for config in (GatewayAcademia.objects.using(_alias())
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
        "pix_automatico_psp_url": (
            config.pix_automatico_psp_url if config else ""),
        "pix_automatico_chave": (
            config.pix_automatico_chave if config else ""),
        "pix_automatico_configurado":
            pix_automatico_configurado(academia_id),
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

    config, _criada = GatewayAcademia.objects.using(_alias()) \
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
    config.pix_automatico_psp_url = (
        dados.get("pix_automatico_psp_url") or "").strip()
    config.pix_automatico_chave = (
        dados.get("pix_automatico_chave") or "").strip()
    token_psp = (dados.get("pix_automatico_token") or "").strip()
    if token_psp:
        config.pix_automatico_token_cifrado = cifrar_segredo(token_psp)
    for nome, _r, _ok, _d in METODOS:
        setattr(config, nome, bool(dados.get(nome)))
    config.atualizado_por = ator
    config.save(using=_alias())
    return config
