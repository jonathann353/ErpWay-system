"""Gmail API HTTPS: mock, sem rede nem segredo real."""

import base64
from unittest import mock

from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase, override_settings

from aluno.dominios.contas import convites
from erpway import email_backends

CONFIG = dict(
    EMAIL_BACKEND="erpway.email_backends.GmailApiEmailBackend",
    DEFAULT_FROM_EMAIL="erp@exemplo.com",
    ERP_GMAIL_CLIENT_ID="client-id-teste",
    ERP_GMAIL_CLIENT_SECRET="segredo-teste",
    ERP_GMAIL_REFRESH_TOKEN="refresh-teste",
    ERP_GMAIL_USER_ID="me",
)


class _Resposta:
    def __init__(self, status, dados=None):
        self.status_code = status
        self._dados = dados or {}

    def json(self):
        return self._dados


def _mensagem():
    email = EmailMultiAlternatives(
        subject="Convite", body="Texto puro",
        from_email="erp@exemplo.com", to=["resp@exemplo.com"])
    email.attach_alternative("<p>HTML</p>", "text/html")
    email.attach("logo.png", b"\x89PNG-fake", "image/png")
    return email


@override_settings(**CONFIG)
class GmailApiTests(SimpleTestCase):
    def test_envia_raw_com_html_e_anexo(self):
        respostas = [_Resposta(200, {"access_token": "tok"}),
                     _Resposta(200, {"id": "1"})]
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=respostas) as post:
            enviados = email_backends.GmailApiEmailBackend(
            ).send_messages([_mensagem()])
        self.assertEqual(enviados, 1)
        self.assertIn("oauth2.googleapis.com", post.call_args_list[0].args[0])
        envio = post.call_args_list[1]
        self.assertIn("gmail.googleapis.com", envio.args[0])
        bruto = base64.urlsafe_b64decode(envio.kwargs["json"]["raw"])
        self.assertIn(b"Texto puro", bruto)
        self.assertIn(b"text/html", bruto)
        self.assertIn(b"logo.png", bruto)

    def test_erro_sem_segredo_no_texto(self):
        with mock.patch.object(
                email_backends.requests, "post",
                return_value=_Resposta(401)):
            with self.assertRaises(
                    email_backends.GmailApiErro) as ctx:
                email_backends.GmailApiEmailBackend(
                ).send_messages([_mensagem()])
        self.assertNotIn("segredo-teste", str(ctx.exception))
        self.assertNotIn("refresh-teste", str(ctx.exception))

    def test_fail_silently(self):
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=OSError("rede")):
            self.assertEqual(
                email_backends.GmailApiEmailBackend(
                    fail_silently=True).send_messages([_mensagem()]),
                0)

    def test_email_configurado(self):
        self.assertTrue(convites.email_configurado())

    @override_settings(ERP_GMAIL_REFRESH_TOKEN="")
    def test_sem_refresh_token_nao_configurado(self):
        self.assertFalse(convites.email_configurado())
