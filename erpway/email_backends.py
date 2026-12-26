"""Backend Gmail API (HTTPS) para hosts que bloqueiam SMTP.

Render free bloqueia as portas SMTP usuais; a Gmail API sai por
HTTPS (443). Credenciais OAuth (client id/secret + refresh token)
vem somente do ambiente -- nunca do repositorio -- e nunca sao
logadas: erro volta como classe/status/codigo seguro, sem corpo
da resposta. Sucesso so conta com ``id`` devolvido pela Gmail API
e deixa log com id/thread mascarados, para distinguir "Gmail
aceitou" de "chegou na caixa" sem expor endereco nem segredo.
SMTP continua o padrao local (fallback sem as variaveis Gmail).
"""

import base64
import logging
import re
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)

TOKEN_URL = "https://oauth2.googleapis.com/token"
ENVIO_URL = ("https://gmail.googleapis.com/gmail/v1/users/"
             "{usuario}/messages/send")
_CODIGO_SEGURO = re.compile(r"^[A-Za-z0-9_.\-]{1,80}$")


class GmailApiErro(RuntimeError):
    """Falha da Gmail API sem segredo nem corpo da resposta."""


def gmail_api_configurado():
    return all(getattr(settings, nome, "") for nome in (
        "ERP_GMAIL_CLIENT_ID", "ERP_GMAIL_CLIENT_SECRET",
        "ERP_GMAIL_REFRESH_TOKEN"))


def mascarar_identificador(valor):
    """Mascara id/thread: inicio e fim bastam para conferir."""
    texto = str(valor or "")
    if len(texto) <= 8:
        return "***" if texto else ""
    return f"{texto[:4]}...{texto[-4:]}"


def mascarar_email(endereco):
    """Mascara a parte local; dominio ajuda no diagnostico."""
    _nome, email = parseaddr(str(endereco or ""))
    local, separador, dominio = email.partition("@")
    if not separador or not local or not dominio:
        return "***"
    return f"{local[:1]}***@{dominio}"


def _json_seguro(resposta):
    try:
        dados = resposta.json()
    except Exception:
        return {}
    return dados if isinstance(dados, dict) else {}


def _codigo_seguro(valor):
    texto = str(valor or "")
    return texto if _CODIGO_SEGURO.match(texto) else ""


def _erro_http(contexto, resposta):
    """Erro com HTTP e codigo do Google, sem mensagem/corpo.

    A mensagem livre da API pode citar endereco ou detalhe da
    conta; so entram codigos curtos de formato conhecido
    (``error``, ``error.status``, ``errors[].reason``).
    """
    dados = _json_seguro(resposta)
    codigos = []
    erro = dados.get("error")
    if isinstance(erro, str):
        codigos.append(_codigo_seguro(erro))
    elif isinstance(erro, dict):
        codigos.append(_codigo_seguro(erro.get("status")))
        for item in erro.get("errors") or []:
            if isinstance(item, dict):
                codigos.append(_codigo_seguro(item.get("reason")))
    codigos = [codigo for codigo in dict.fromkeys(codigos) if codigo]
    detalhe = f" [{', '.join(codigos)}]" if codigos else ""
    return GmailApiErro(
        f"{contexto} (HTTP {resposta.status_code}){detalhe}")


class GmailApiEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        self.timeout = getattr(settings, "EMAIL_TIMEOUT", 10) or 10
        # Resultado mascarado do ultimo envio (diagnostico).
        self.ultimos_resultados = []

    def _access_token(self):
        if not gmail_api_configurado():
            raise GmailApiErro(
                "Gmail API nao configurada (variaveis ERP_GMAIL_*)")
        resposta = requests.post(TOKEN_URL, data={
            "client_id": settings.ERP_GMAIL_CLIENT_ID,
            "client_secret": settings.ERP_GMAIL_CLIENT_SECRET,
            "refresh_token": settings.ERP_GMAIL_REFRESH_TOKEN,
            "grant_type": "refresh_token",
        }, timeout=self.timeout)
        if resposta.status_code != 200:
            raise _erro_http("OAuth Gmail recusou", resposta)
        token = _json_seguro(resposta).get("access_token", "")
        if not token:
            raise GmailApiErro("OAuth Gmail sem access_token")
        return token

    @staticmethod
    def _validar_e_serializar(mensagem):
        destinatarios = list(mensagem.recipients() or [])
        if not destinatarios:
            raise GmailApiErro("E-mail sem destinatario")
        if not (mensagem.from_email or "").strip():
            raise GmailApiErro("E-mail sem remetente")
        bruto = mensagem.message().as_bytes()
        cabecalhos = BytesParser(policy=policy.default).parsebytes(
            bruto, headersonly=True)
        # Raw sem To/From/Subject e recusado ou some na caixa:
        # melhor falhar aqui, com motivo, do que fingir envio.
        for nome in ("To", "From", "Subject"):
            if not str(cabecalhos.get(nome) or "").strip():
                raise GmailApiErro(
                    f"E-mail sem cabecalho {nome}")
        return bruto, destinatarios

    @staticmethod
    def _thread_id(mensagem):
        cabecalhos = getattr(mensagem, "extra_headers", {}) or {}
        for nome in ("X-Gmail-Thread-Id", "X-Thread-Id"):
            valor = str(cabecalhos.get(nome) or "").strip()
            if valor:
                return valor
        return ""

    def send_messages(self, email_messages):
        mensagens = list(email_messages or [])
        if not mensagens:
            return 0
        self.ultimos_resultados = []
        try:
            # Valida/serializa tudo antes de pedir token: mensagem
            # invalida nao gasta rede nem parece falha do Google.
            preparadas = [
                (mensagem, *self._validar_e_serializar(mensagem))
                for mensagem in mensagens]
            token = self._access_token()
            usuario = getattr(
                settings, "ERP_GMAIL_USER_ID", "") or "me"
            enviados = 0
            for mensagem, bruto, destinatarios in preparadas:
                payload = {
                    "raw": base64.urlsafe_b64encode(
                        bruto).decode(),
                }
                thread_id = self._thread_id(mensagem)
                if thread_id:
                    payload["threadId"] = thread_id
                resposta = requests.post(
                    ENVIO_URL.format(usuario=usuario),
                    json=payload,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=self.timeout)
                if resposta.status_code not in (200, 201):
                    raise _erro_http(
                        "Gmail API recusou o envio", resposta)
                dados = _json_seguro(resposta)
                message_id = str(dados.get("id") or "")
                if not message_id:
                    # HTTP 200 sem id nao prova aceitacao: nao
                    # contar como enviado nem carimbar convite.
                    raise GmailApiErro(
                        "Gmail API respondeu sem id da mensagem "
                        f"(HTTP {resposta.status_code})")
                resultado = {
                    "http_status": resposta.status_code,
                    "message_id_mascarado":
                        mascarar_identificador(message_id),
                    "thread_id_mascarado":
                        mascarar_identificador(
                            dados.get("threadId") or thread_id),
                    "remetente_mascarado": mascarar_email(
                        mensagem.from_email),
                    "destinatarios_mascarados": [
                        mascarar_email(endereco)
                        for endereco in destinatarios],
                }
                self.ultimos_resultados.append(resultado)
                logger.info(
                    "Gmail API aceitou envio: HTTP %s, "
                    "message_id %s, thread_id %s, de %s para %s",
                    resultado["http_status"],
                    resultado["message_id_mascarado"],
                    resultado["thread_id_mascarado"] or "-",
                    resultado["remetente_mascarado"],
                    ", ".join(
                        resultado["destinatarios_mascarados"]))
                enviados += 1
            return enviados
        except Exception:
            if self.fail_silently:
                return 0
            raise
