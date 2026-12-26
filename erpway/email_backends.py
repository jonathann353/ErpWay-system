"""Backend Gmail API (HTTPS) para hosts que bloqueiam SMTP.

Render free bloqueia as portas SMTP usuais; a Gmail API sai por
HTTPS (443). Credenciais OAuth (client id/secret + refresh token)
vem somente do ambiente -- nunca do repositorio -- e nunca sao
logadas: erro volta como classe/status, sem corpo da resposta.
SMTP continua o padrao local (fallback sem as variaveis Gmail).
"""

import base64

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

TOKEN_URL = "https://oauth2.googleapis.com/token"
ENVIO_URL = ("https://gmail.googleapis.com/gmail/v1/users/"
             "{usuario}/messages/send")


class GmailApiErro(RuntimeError):
    """Falha da Gmail API sem segredo nem corpo da resposta."""


def gmail_api_configurado():
    return all(getattr(settings, nome, "") for nome in (
        "ERP_GMAIL_CLIENT_ID", "ERP_GMAIL_CLIENT_SECRET",
        "ERP_GMAIL_REFRESH_TOKEN"))


class GmailApiEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        self.timeout = getattr(settings, "EMAIL_TIMEOUT", 10) or 10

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
            raise GmailApiErro(
                f"OAuth Gmail recusou (HTTP {resposta.status_code})")
        token = (resposta.json() or {}).get("access_token", "")
        if not token:
            raise GmailApiErro("OAuth Gmail sem access_token")
        return token

    def send_messages(self, email_messages):
        mensagens = list(email_messages or [])
        if not mensagens:
            return 0
        try:
            token = self._access_token()
            usuario = getattr(
                settings, "ERP_GMAIL_USER_ID", "") or "me"
            enviados = 0
            for mensagem in mensagens:
                bruto = mensagem.message().as_bytes()
                raw = base64.urlsafe_b64encode(bruto).decode()
                resposta = requests.post(
                    ENVIO_URL.format(usuario=usuario),
                    json={"raw": raw},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=self.timeout)
                if resposta.status_code not in (200, 201):
                    raise GmailApiErro(
                        "Gmail API recusou o envio "
                        f"(HTTP {resposta.status_code})")
                enviados += 1
            return enviados
        except Exception:
            if self.fail_silently:
                return 0
            raise
