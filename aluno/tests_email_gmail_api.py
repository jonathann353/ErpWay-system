"""Gmail API HTTPS e diagnostico: mock, sem rede nem segredo."""

import base64
from email import policy
from email.parser import BytesParser
from io import StringIO
from unittest import mock

from django.core.mail import EmailMultiAlternatives
from django.core.management import call_command
from django.core.management.base import CommandError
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
MESSAGE_ID = "18f0mensagemdiagnostico42"
THREAD_ID = "18f0threaddiagnostico99"


class _Resposta:
    def __init__(self, status, dados=None):
        self.status_code = status
        self._dados = dados or {}

    def json(self):
        return self._dados


def _mensagem(**kwargs):
    email = EmailMultiAlternatives(
        subject="Convite", body="Texto puro",
        from_email="erp@exemplo.com", to=["resp@exemplo.com"],
        **kwargs)
    email.attach_alternative("<p>HTML</p>", "text/html")
    email.attach("logo.png", b"\x89PNG-fake", "image/png")
    return email


def _respostas_ok():
    return [
        _Resposta(200, {"access_token": "tok"}),
        _Resposta(200, {"id": MESSAGE_ID,
                        "threadId": THREAD_ID}),
    ]


@override_settings(**CONFIG)
class GmailApiTests(SimpleTestCase):
    def test_envia_raw_com_html_e_anexo(self):
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=_respostas_ok()) as post:
            backend = email_backends.GmailApiEmailBackend()
            enviados = backend.send_messages([_mensagem()])
        self.assertEqual(enviados, 1)
        self.assertIn("oauth2.googleapis.com", post.call_args_list[0].args[0])
        envio = post.call_args_list[1]
        self.assertIn("gmail.googleapis.com", envio.args[0])
        self.assertNotIn("threadId", envio.kwargs["json"])
        bruto = base64.urlsafe_b64decode(envio.kwargs["json"]["raw"])
        self.assertIn(b"Texto puro", bruto)
        self.assertIn(b"text/html", bruto)
        self.assertIn(b"logo.png", bruto)
        cabecalhos = BytesParser(policy=policy.default).parsebytes(
            bruto, headersonly=True)
        self.assertEqual(str(cabecalhos["To"]), "resp@exemplo.com")
        self.assertEqual(str(cabecalhos["From"]), "erp@exemplo.com")
        self.assertEqual(str(cabecalhos["Subject"]), "Convite")
        resultado = backend.ultimos_resultados[0]
        self.assertEqual(resultado["http_status"], 200)
        self.assertNotIn(MESSAGE_ID, str(resultado))
        self.assertNotIn("resp@exemplo.com", str(resultado))

    def test_thread_id_vai_no_payload(self):
        mensagem = _mensagem(
            headers={"X-Gmail-Thread-Id": THREAD_ID})
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=_respostas_ok()) as post:
            email_backends.GmailApiEmailBackend().send_messages(
                [mensagem])
        envio = post.call_args_list[1]
        self.assertEqual(
            envio.kwargs["json"]["threadId"], THREAD_ID)

    def test_sucesso_loga_id_mascarado(self):
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=_respostas_ok()):
            with self.assertLogs(
                    "erpway.email_backends", level="INFO") as log:
                email_backends.GmailApiEmailBackend(
                ).send_messages([_mensagem()])
        texto = "\n".join(log.output)
        self.assertIn("Gmail API aceitou envio", texto)
        self.assertIn(
            email_backends.mascarar_identificador(MESSAGE_ID),
            texto)
        self.assertNotIn(MESSAGE_ID, texto)
        self.assertNotIn(THREAD_ID, texto)
        self.assertNotIn("resp@exemplo.com", texto)
        self.assertNotIn("segredo-teste", texto)

    def test_http_200_sem_id_nao_conta_como_enviado(self):
        respostas = [_Resposta(200, {"access_token": "tok"}),
                     _Resposta(200, {})]
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=respostas):
            with self.assertRaises(
                    email_backends.GmailApiErro) as ctx:
                email_backends.GmailApiEmailBackend(
                ).send_messages([_mensagem()])
        self.assertIn("sem id", str(ctx.exception))

    def test_sem_destinatario_recusa_antes_da_rede(self):
        mensagem = EmailMultiAlternatives(
            subject="Teste", body="Texto",
            from_email="erp@exemplo.com", to=[])
        with mock.patch.object(
                email_backends.requests, "post") as post:
            with self.assertRaises(email_backends.GmailApiErro):
                email_backends.GmailApiEmailBackend(
                ).send_messages([mensagem])
        post.assert_not_called()

    def test_erro_sem_segredo_no_texto(self):
        with mock.patch.object(
                email_backends.requests, "post",
                return_value=_Resposta(401)):
            with self.assertRaises(
                    email_backends.GmailApiErro) as ctx:
                email_backends.GmailApiEmailBackend(
                ).send_messages([_mensagem()])
        self.assertIn("HTTP 401", str(ctx.exception))
        self.assertNotIn("segredo-teste", str(ctx.exception))
        self.assertNotIn("refresh-teste", str(ctx.exception))

    def test_erro_mostra_codigo_sem_mensagem_livre(self):
        respostas = [
            _Resposta(200, {"access_token": "tok"}),
            _Resposta(403, {"error": {
                "status": "PERMISSION_DENIED",
                "message": "conta resp@exemplo.com segredo-teste",
                "errors": [{"reason": "insufficientPermissions"}],
            }}),
        ]
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=respostas):
            with self.assertRaises(
                    email_backends.GmailApiErro) as ctx:
                email_backends.GmailApiEmailBackend(
                ).send_messages([_mensagem()])
        texto = str(ctx.exception)
        self.assertIn("HTTP 403", texto)
        self.assertIn("PERMISSION_DENIED", texto)
        self.assertIn("insufficientPermissions", texto)
        self.assertNotIn("resp@exemplo.com", texto)
        self.assertNotIn("segredo-teste", texto)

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


@override_settings(**CONFIG)
class DiagnosticoEmailTests(SimpleTestCase):
    def test_simulacao_nao_envia_e_mascara(self):
        saida = StringIO()
        with mock.patch.object(
                email_backends.requests, "post") as post:
            call_command(
                "diagnostico_email", para="resp@exemplo.com",
                stdout=saida)
        post.assert_not_called()
        texto = saida.getvalue()
        self.assertIn("Simulacao: nada foi enviado", texto)
        self.assertIn("r***@exemplo.com", texto)
        self.assertNotIn("resp@exemplo.com", texto)
        self.assertNotIn("segredo-teste", texto)
        self.assertNotIn("refresh-teste", texto)

    def test_enviar_mostra_http_e_id_mascarados(self):
        saida = StringIO()
        with mock.patch.object(
                email_backends.requests, "post",
                side_effect=_respostas_ok()):
            call_command(
                "diagnostico_email", para="resp@exemplo.com",
                enviar=True, stdout=saida)
        texto = saida.getvalue()
        self.assertIn("Mensagens aceitas: 1", texto)
        self.assertIn("HTTP 200", texto)
        self.assertIn(
            email_backends.mascarar_identificador(MESSAGE_ID),
            texto)
        self.assertNotIn(MESSAGE_ID, texto)
        self.assertNotIn(THREAD_ID, texto)
        self.assertNotIn("resp@exemplo.com", texto)
        self.assertNotIn("segredo-teste", texto)

    def test_destino_invalido_nao_envia(self):
        with mock.patch.object(
                email_backends.requests, "post") as post:
            with self.assertRaises(CommandError):
                call_command(
                    "diagnostico_email", para="nao-e-email",
                    enviar=True, stdout=StringIO())
        post.assert_not_called()
