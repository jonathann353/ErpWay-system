"""Conexao autorizada OAuth do Mercado Pago por academia.

Fluxo padrao de mercado (marketplace): a academia clica
"Conectar Mercado Pago", autoriza a aplicacao WayGym na conta
dela e volta pelo callback; nenhum token e colado na mao. As
credenciais da aplicacao WayGym (client_id/client_secret) vivem
so no ambiente do servidor; access/refresh tokens da academia
ficam cifrados no banco e nunca voltam para a tela.

O access token vale 180 dias; o refresh automatico troca antes
de vencer (refresh token rotaciona a cada uso, por isso a troca
roda com trava na linha da academia). Desconectar apaga os
tokens locais; o Mercado Pago nao documenta endpoint publico de
revogacao, entao a tela orienta revogar tambem na conta dela.
"""

import base64
import hashlib
import logging
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..core.servicos import ErroDominio
from . import gateway as gateway_mod

logger = logging.getLogger(__name__)

TOKEN_URL = "https://api.mercadopago.com/oauth/token"
TIMEOUT = 20
# Renova com folga: token de 180 dias nao pode vencer no meio de
# uma cobranca recorrente.
MARGEM_RENOVACAO = timedelta(days=7)


def aplicacao_configurada():
    return bool(settings.MERCADO_PAGO_OAUTH_CLIENT_ID
                and settings.MERCADO_PAGO_OAUTH_CLIENT_SECRET)


def redirect_uri():
    if settings.MERCADO_PAGO_OAUTH_REDIRECT_URI:
        return settings.MERCADO_PAGO_OAUTH_REDIRECT_URI
    base = (getattr(settings, "ERP_BASE_URL", "") or "").rstrip("/")
    if base:
        return f"{base}/financeiro/mercadopago/callback/"
    return ""


def oauth_disponivel():
    """Botao so aparece com aplicacao e redirect configurados."""
    return aplicacao_configurada() and bool(redirect_uri())


def gerar_pkce():
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def url_autorizacao(state, code_challenge=""):
    if not oauth_disponivel():
        raise ErroDominio(
            "A conexão autorizada aguarda a aplicação WayGym ser "
            "configurada no servidor (client_id, client_secret e "
            "redirect). Fale com o suporte.", status=503)
    parametros = {
        "client_id": settings.MERCADO_PAGO_OAUTH_CLIENT_ID,
        "response_type": "code",
        "platform_id": "mp",
        "state": state,
        "redirect_uri": redirect_uri(),
    }
    if code_challenge:
        parametros["code_challenge"] = code_challenge
        parametros["code_challenge_method"] = "S256"
    return (f"{settings.MERCADO_PAGO_OAUTH_AUTH_URL}?"
            f"{urlencode(parametros)}")


def _pedir_token(corpo, transporte=None):
    enviar = transporte or requests.post
    try:
        resposta = enviar(TOKEN_URL, json=corpo, timeout=TIMEOUT)
    except Exception:
        logger.exception("Falha de rede no OAuth do Mercado Pago")
        raise ErroDominio(
            "Não foi possível falar com o Mercado Pago agora. "
            "Tente conectar de novo em alguns minutos.", status=502)
    try:
        dados = resposta.json()
    except Exception:
        dados = {}
    if resposta.status_code >= 400 or not dados.get("access_token"):
        motivo = ""
        if isinstance(dados, dict):
            motivo = str(dados.get("message")
                         or dados.get("error") or "")[:200]
        raise ErroDominio(
            "O Mercado Pago recusou a conexão"
            + (f": {motivo}" if motivo else
               f" (erro {resposta.status_code})")
            + ". Confira se a aplicação WayGym está aprovada "
              "para marketplace e tente de novo.", status=502)
    return dados


def trocar_codigo(code, code_verifier="", transporte=None):
    corpo = {
        "client_id": settings.MERCADO_PAGO_OAUTH_CLIENT_ID,
        "client_secret": settings.MERCADO_PAGO_OAUTH_CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri(),
    }
    if code_verifier:
        corpo["code_verifier"] = code_verifier
    if settings.MERCADO_PAGO_OAUTH_TEST_TOKEN:
        corpo["test_token"] = True
    return _pedir_token(corpo, transporte=transporte)


def _aplicar_tokens(config, dados, ator=None):
    from ..plataforma.dois_fatores import cifrar_segredo
    config.access_token_cifrado = cifrar_segredo(dados["access_token"])
    if dados.get("refresh_token"):
        config.oauth_refresh_token_cifrado = cifrar_segredo(
            dados["refresh_token"])
    if dados.get("public_key"):
        config.public_key = str(dados["public_key"])[:200]
    config.oauth_user_id = str(dados.get("user_id") or "")[:80]
    config.oauth_scope = str(dados.get("scope") or "")[:300]
    config.oauth_status = "conectado"
    config.origem_conexao = "oauth"
    agora = timezone.now()
    if config.oauth_conectado_em is None:
        config.oauth_conectado_em = agora
    try:
        expira_em = int(dados.get("expires_in") or 0)
    except (TypeError, ValueError):
        expira_em = 0
    config.oauth_expira_em = (
        agora + timedelta(seconds=expira_em)) if expira_em else None
    if ator is not None:
        config.atualizado_por = ator
    config.save(using=gateway_mod._alias())
    return config


def salvar_conexao(academia, dados, ator=None):
    from ...models_plataforma import GatewayAcademia
    if not gateway_mod.oauth_colunas_disponiveis():
        raise ErroDominio(
            "A conexão autorizada aguarda a migration 0021 ser "
            "aplicada. Nada foi salvo.", status=503)
    config, _criada = GatewayAcademia.objects.using(
        gateway_mod._alias()).get_or_create(academia=academia)
    return _aplicar_tokens(config, dados, ator=ator)


def precisa_renovar(config):
    return bool(
        getattr(config, "origem_conexao", "") == "oauth"
        and getattr(config, "oauth_refresh_token_cifrado", "")
        and config.oauth_expira_em is not None
        and config.oauth_expira_em <= timezone.now() + MARGEM_RENOVACAO)


def renovar_se_preciso(academia_id, transporte=None):
    """Refresh automatico com trava; devolve token valido ou ''.

    Refresh token rotaciona a cada uso: duas cobrancas simultaneas
    nao podem trocar ao mesmo tempo e invalidar uma a outra.
    """
    config = gateway_mod._config(academia_id)
    if config is None or not precisa_renovar(config):
        return ""
    from ...models_plataforma import GatewayAcademia
    alias = gateway_mod._alias()
    try:
        with transaction.atomic(using=alias):
            travada = (GatewayAcademia.objects.using(alias)
                       .select_for_update()
                       .filter(pk=config.pk).first())
            if travada is None or not precisa_renovar(travada):
                return gateway_mod._decifrar(
                    travada.access_token_cifrado) if travada else ""
            refresh = gateway_mod._decifrar(
                travada.oauth_refresh_token_cifrado)
            if not refresh or not aplicacao_configurada():
                return ""
            dados = _pedir_token({
                "client_id": settings.MERCADO_PAGO_OAUTH_CLIENT_ID,
                "client_secret":
                    settings.MERCADO_PAGO_OAUTH_CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            }, transporte=transporte)
            _aplicar_tokens(travada, dados)
            return dados["access_token"]
    except ErroDominio:
        # Nao derruba a cobranca: token atual pode ainda valer;
        # vencido, o provedor recusa com motivo e a tela mostra
        # a conexao para reconectar.
        logger.warning(
            "Refresh OAuth da academia %s recusado", academia_id)
        _marcar_status(academia_id, "renovacao_recusada")
        return ""
    except Exception:
        logger.exception(
            "Falha ao renovar OAuth da academia %s", academia_id)
        return ""


def _marcar_status(academia_id, status):
    try:
        from ...models_plataforma import GatewayAcademia
        GatewayAcademia.objects.using(gateway_mod._alias()).filter(
            academia_id=academia_id).update(oauth_status=status)
    except Exception:
        pass


def desconectar(academia, ator=None):
    """Apaga tokens locais; revogacao na conta e no Mercado Pago."""
    from ...models_plataforma import GatewayAcademia
    config = GatewayAcademia.objects.using(gateway_mod._alias()) \
        .filter(academia=academia).first()
    if config is None:
        return None
    config.access_token_cifrado = ""
    if gateway_mod.oauth_colunas_disponiveis():
        config.oauth_refresh_token_cifrado = ""
        config.oauth_user_id = ""
        config.oauth_scope = ""
        config.oauth_status = "desconectado"
        config.oauth_conectado_em = None
        config.oauth_expira_em = None
        config.origem_conexao = "manual"
    config.atualizado_por = ator
    config.save(using=gateway_mod._alias())
    return config
