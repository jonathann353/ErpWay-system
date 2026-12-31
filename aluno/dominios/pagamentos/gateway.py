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

def ambiente_gateway():
    """Ambiente do gateway decidido pelo servidor.

    Decisao do Jonathan (2026-12-31): o campo Ambiente some
    do admin (admin e sempre producao na operacao real,
    teste e papel do dono) e quem decide e o servidor pelo
    ERP_AMBIENTE da implantacao: producao -> producao;
    staging/desenvolvimento/teste -> teste (sandbox), para a
    prova sandbox no staging seguir funcionando.
    """
    declarado = getattr(settings, "ERP_AMBIENTE", "") or ""
    return "producao" if declarado == "producao" else "teste"


# Pix Automatico nao e campo de gateway: Mercado Pago, Asaas
# e os demais nao oferecem URL/token de PSP; o metodo roda
# na API Pix do PSP/banco da academia. Por isso os campos
# PSP e o interruptor sairam do Financeiro do admin (o motor
# no servidor segue para quando houver superficie do dono).
METODOS_ADMIN = tuple(
    metodo for metodo in METODOS
    if metodo[0] != "pix_automatico")


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


CAMPOS_OAUTH = (
    "origem_conexao", "oauth_refresh_token_cifrado",
    "oauth_user_id", "oauth_scope", "oauth_status",
    "oauth_conectado_em", "oauth_expira_em",
    "conta_externa_id", "chave_pix", "nome_recebedor",
    "cidade_recebedor",
)


def oauth_colunas_disponiveis():
    from ..core.schema import DISPONIVEL, estado_colunas
    return estado_colunas(
        _alias(), "plataforma_gateway_academia",
        CAMPOS_OAUTH) == DISPONIVEL


def _config(academia_id):
    if not academia_id:
        return None
    try:
        from ...models_plataforma import GatewayAcademia
        return (GatewayAcademia.objects.using(_alias())
                .filter(academia_id=academia_id).first())
    except DatabaseError:
        # Pre-0021: colunas OAuth ainda nao existem; relê sem elas
        # para o gateway ja provado seguir funcionando.
        try:
            from ...models_plataforma import GatewayAcademia
            config = (GatewayAcademia.objects.using(_alias())
                      .defer(*CAMPOS_OAUTH)
                      .filter(academia_id=academia_id).first())
            if config is not None:
                config._oauth_indisponivel = True
            return config
        except Exception:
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
        # Conexao autorizada: renova antes de vencer para os
        # metodos existentes seguirem na conta conectada.
        if token and not getattr(config, "_oauth_indisponivel", False):
            from . import oauth_mp
            if oauth_mp.precisa_renovar(config):
                token = oauth_mp.renovar_se_preciso(academia_id) or token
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
    config = _config(academia_id)
    if config is not None and config.gateway == "banco_direto":
        return bool(getattr(config, "chave_pix", ""))
    if config is not None and config.gateway == "stripe":
        return bool(getattr(config, "conta_externa_id", "")
                    or config.access_token_cifrado)
    _token, _segredo, origem = credenciais(academia_id)
    return origem == "academia"


def gateway_da_academia(academia_id):
    config = _config(academia_id)
    return config.gateway if config else "mercadopago"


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
    from .adaptadores import ROTULOS, SUPORTE
    gateway = gateway_da_academia(academia_id)
    if metodo not in SUPORTE.get(gateway, set()):
        raise ErroDominio(
            f"{rotulo} não é oferecido pelo "
            f"{ROTULOS.get(gateway, gateway)} nesta integração. "
            "Fale com a administração para pagar a mensalidade.",
            status=403)
    if not metodo_ativo(academia_id, metodo):
        raise ErroDominio(
            f"{rotulo} está desativado nesta academia. "
            "Fale com a administração para pagar a mensalidade.",
            status=403)
    if gateway == "banco_direto" and metodo == "pix_manual" \
            and not conta_conectada(academia_id):
        raise ErroDominio(
            "Pix aguarda a academia cadastrar a chave Pix dela "
            "em Financeiro. Fale com a administração para pagar "
            "a mensalidade.", status=403)
    # Metodo novo so cobra na conta da propria academia: nunca
    # na credencial global legada (dinheiro no lugar errado).
    if metodo == "pix_automatico":
        if not pix_automatico_configurado(academia_id):
            raise ErroDominio(
                "Pix Automático aguarda a academia conectar o "
                "PSP dela em Financeiro. Fale com a administração "
                "para pagar a mensalidade.", status=403)
    elif gateway == "banco_direto" and metodo == "boleto_hibrido" \
            and not pix_automatico_configurado(academia_id):
        raise ErroDominio(
            "Boleto pelo banco direto aguarda a academia conectar "
            "a API do banco/PSP dela em Financeiro. Fale com a "
            "administração para pagar a mensalidade.", status=403)
    elif gateway != "mercadopago" and not conta_conectada(academia_id):
        # Pix de outro gateway sem conta dele nunca cai na
        # credencial global do Mercado Pago (dinheiro errado).
        raise ErroDominio(
            f"{rotulo} aguarda a academia conectar a conta dela "
            "em Financeiro. Fale com a administração para pagar "
            "a mensalidade.", status=403)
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


def urls_webhook(academia_id, base):
    """URL de webhook de cada gateway para colar no painel dele.

    Mercado Pago notifica em /webhook/; os demais em
    /webhook/<gateway>/. A base e a publica do sistema
    (ERP_BASE_URL) ou o endereco atual da tela.
    """
    from .adaptadores import ROTULOS
    base = (base or "").rstrip("/")
    atual = gateway_da_academia(academia_id)
    return [
        {"nome": nome, "rotulo": rotulo,
         "atual": nome == atual,
         "url": (f"{base}/webhook/" if nome == "mercadopago"
                 else f"{base}/webhook/{nome}/") if base else ""}
        for nome, rotulo in ROTULOS.items()]


def resumo_para_admin(academia_id, base=""):
    config = _config(academia_id)
    _token, _segredo, origem = credenciais(academia_id)
    return {
        "gateway": config.gateway if config else "mercadopago",
        "ambiente": ambiente_gateway(),
        "configurado": bool(config and config.configurado),
        "webhook_configurado": bool(
            config and config.webhook_secret_cifrado),
        "origem": origem,
        "public_key": config.public_key if config else "",
        "pix_automatico_psp_url": (
            config.pix_automatico_psp_url if config else ""),
        "pix_automatico_chave": (
            config.pix_automatico_chave if config else ""),
        "pix_automatico_configurado":
            pix_automatico_configurado(academia_id),
        "oauth": _resumo_oauth(config),
        "urls_webhook": urls_webhook(academia_id, base),
        "gateways": _resumo_gateways(config),
        "chave_pix": getattr(config, "chave_pix", "") if config else "",
        "nome_recebedor": getattr(config, "nome_recebedor", "") if config else "",
        "cidade_recebedor": getattr(config, "cidade_recebedor", "") if config else "",
        "conta_externa_id": getattr(config, "conta_externa_id", "") if config else "",
        "metodos": _resumo_metodos(academia_id, config),
    }


def _resumo_metodos(academia_id, config):
    from .adaptadores import SUPORTE
    gateway = config.gateway if config else "mercadopago"
    suporte = SUPORTE.get(gateway, set())
    return [
        {"nome": nome, "rotulo": rotulo,
         "implementado": ok, "descricao": descricao,
         "suportado": nome in suporte,
         "ativo": metodo_ativo(academia_id, nome)}
        for nome, rotulo, ok, descricao in METODOS_ADMIN]


def _resumo_oauth(config):
    from . import oauth_mp
    disponivel = oauth_mp.oauth_disponivel()
    if config is None or getattr(config, "_oauth_indisponivel", False):
        return {"disponivel": disponivel, "conectado": False,
                "aguarda_0021": bool(config is not None
                                     and getattr(
                                         config, "_oauth_indisponivel",
                                         False)),
                "status": "", "expira_em": None, "user_id": ""}
    return {
        "disponivel": disponivel,
        "conectado": bool(config.origem_conexao == "oauth"
                          and config.access_token_cifrado),
        "aguarda_0021": False,
        "status": config.oauth_status,
        "expira_em": config.oauth_expira_em,
        "user_id": config.oauth_user_id,
        "origem": config.origem_conexao,
    }


def _resumo_gateways(config):
    from .adaptadores import ROTULOS, SUPORTE
    atual = config.gateway if config else "mercadopago"
    return [{"nome": nome, "rotulo": rotulo,
             "atual": nome == atual,
             "metodos": sorted(SUPORTE[nome])}
            for nome, rotulo in ROTULOS.items()]


def salvar_configuracao(academia, dados, ator=None):
    """Grava gateway/metodos; segredo vazio mantem o atual."""
    from ..plataforma.dois_fatores import cifrar_segredo
    from ...models_plataforma import GatewayAcademia

    # Chave Pix preenchida normaliza em qualquer gateway (celular
    # ganha +55), para trocar para banco direto depois nao gerar
    # QR que o banco do aluno nao reconhece.
    from .adaptadores import normalizar_chave_pix
    for campo in ("chave_pix",):
        if (dados.get(campo) or "").strip():
            dados = {**dados,
                     campo: normalizar_chave_pix(dados.get(campo))}
    if (dados.get("gateway") or "mercadopago") == "banco_direto":
        dados = {**dados,
                 "chave_pix": normalizar_chave_pix(
                     dados.get("chave_pix")),
                 "nome_recebedor": (
                     dados.get("nome_recebedor") or academia.nome),
                 "cidade_recebedor": (
                     dados.get("cidade_recebedor") or "").strip()}
        if not dados["cidade_recebedor"]:
            raise ErroDominio(
                "Banco direto: informe a cidade do recebedor da "
                "chave Pix para o QR Code ser aceito pelo banco "
                "do aluno.", status=400)
    config = _config(academia.pk)
    if config is None:
        config, _criada = GatewayAcademia.objects.using(_alias()) \
            .get_or_create(academia=academia)
    config.gateway = dados.get("gateway") or "mercadopago"
    config.ambiente = ambiente_gateway()
    config.public_key = (dados.get("public_key") or "").strip()
    token = (dados.get("access_token") or "").strip()
    if token:
        config.access_token_cifrado = cifrar_segredo(token)
        # Chave colada e alternativa avancada: substitui a
        # conexao autorizada e apaga o refresh dela.
        if not getattr(config, "_oauth_indisponivel", False) \
                and oauth_colunas_disponiveis():
            config.origem_conexao = "manual"
            config.oauth_refresh_token_cifrado = ""
            config.oauth_status = ""
            config.oauth_expira_em = None
    segredo = (dados.get("webhook_secret") or "").strip()
    if segredo:
        config.webhook_secret_cifrado = cifrar_segredo(segredo)
    if not getattr(config, "_oauth_indisponivel", False):
        config.chave_pix = (dados.get("chave_pix") or "").strip()
        config.nome_recebedor = (
            dados.get("nome_recebedor") or "").strip()
        config.cidade_recebedor = (
            dados.get("cidade_recebedor") or "").strip()
    # Campos PSP fora da tela do admin: o que ja estava
    # gravado nao e apagado ao salvar (campo escondido nao
    # apaga valor), e o metodo nasce desligado pelo admin.
    for nome, _r, _ok, _d in METODOS:
        setattr(config, nome, bool(dados.get(nome)))
    config.pix_automatico = False
    config.atualizado_por = ator
    if getattr(config, "_oauth_indisponivel", False):
        config.save(using=_alias(), update_fields=[
            "gateway", "ambiente", "public_key",
            "access_token_cifrado", "webhook_secret_cifrado",
            "pix_automatico_psp_url", "pix_automatico_chave",
            "pix_automatico_token_cifrado", "atualizado_por",
            "atualizado_em",
            *[nome for nome, _r, _ok, _d in METODOS]])
    else:
        config.save(using=_alias())
    return config


def testar_conexao(academia_id, transporte=None):
    """Prova a conta conectada sem cobrar nada nem expor segredo.

    Chama uma leitura de identidade/saldo do provedor com a
    credencial da propria academia; banco direto valida chave,
    nome e cidade gerando o BR Code de R$ 0,01 em memoria.
    """
    from . import adaptadores
    config = _config(academia_id)
    gateway = config.gateway if config else "mercadopago"
    rotulo = adaptadores.ROTULOS.get(gateway, gateway)
    if gateway == "banco_direto":
        if config is None:
            raise ErroDominio(
                "Banco direto aguarda chave Pix, nome e cidade "
                "em Financeiro.", status=403)
        adaptadores.br_code_pix(
            config.chave_pix, config.nome_recebedor,
            config.cidade_recebedor, "0.01", "WGTESTE")
        return f"{rotulo}: chave Pix, nome e cidade válidos."
    if gateway == "mercadopago":
        token, _segredo, origem = credenciais(academia_id)
        if origem != "academia" or not token:
            raise ErroDominio(
                "Mercado Pago aguarda conectar a conta da "
                "academia em Financeiro.", status=403)
        cliente_mercadopago(academia_id, transporte).testar()
        return f"{rotulo}: conta da academia respondeu."
    if not conta_conectada(academia_id):
        raise ErroDominio(
            f"{rotulo} aguarda conectar a conta da academia "
            "em Financeiro.", status=403)
    token, _segredo, origem = credenciais(academia_id)
    if origem != "academia" and gateway != "stripe":
        raise ErroDominio(
            f"{rotulo} aguarda a chave da conta da academia "
            "em Financeiro.", status=403)
    cliente = adaptadores.cliente_para(config, token, transporte)
    cliente.testar()
    return f"{rotulo}: conta da academia respondeu."
