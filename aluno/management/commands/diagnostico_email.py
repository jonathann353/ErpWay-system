"""Diagnostico de envio de e-mail com saida mascarada.

Simulacao e o padrao: mostra backend/remetente/destinatario
mascarados e quais variaveis Gmail estao presentes (so nomes),
sem enviar. ``--enviar`` manda um e-mail de teste para o
endereco informado no terminal (argumento ou pergunta) e mostra
HTTP + message_id/thread mascarados quando o backend os devolve.

Nunca imprime segredo, token nem endereco completo: a saida pode
ser colada no chat. ``message_id`` presente prova que a Gmail
API aceitou; nao prova chegada na caixa (spam/destinatario).
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives, get_connection
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.utils import timezone

from erpway.email_backends import (
    GmailApiErro, mascarar_email)

VARIAVEIS_GMAIL = (
    "ERP_GMAIL_CLIENT_ID", "ERP_GMAIL_CLIENT_SECRET",
    "ERP_GMAIL_REFRESH_TOKEN", "ERP_GMAIL_USER_ID")


class Command(BaseCommand):
    help = ("Diagnostico de e-mail mascarado; --enviar manda um "
            "teste para o endereco informado no terminal.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--para", default="",
            help="Destinatario do teste (so no terminal). "
                 "Sem ele, o comando pergunta.")
        parser.add_argument(
            "--enviar", action="store_true",
            help="Envia de verdade. Sem esta opcao, so simula.")

    def handle(self, *args, **options):
        destino = (options.get("para") or "").strip()
        if not destino:
            destino = input(
                "E-mail de destino do teste: ").strip()
        try:
            validate_email(destino)
        except ValidationError:
            raise CommandError(
                "Endereco de destino invalido; nada foi enviado.")
        remetente = getattr(settings, "DEFAULT_FROM_EMAIL", "") or ""
        backend = getattr(settings, "EMAIL_BACKEND", "") or ""
        self.stdout.write(f"Backend: {backend}")
        self.stdout.write(
            f"Remetente: {mascarar_email(remetente)}")
        self.stdout.write(
            f"Destinatario: {mascarar_email(destino)}")
        if backend.endswith("GmailApiEmailBackend"):
            presentes = [
                nome for nome in VARIAVEIS_GMAIL
                if getattr(settings, nome, "")]
            ausentes = [
                nome for nome in VARIAVEIS_GMAIL
                if not getattr(settings, nome, "")]
            self.stdout.write(
                "Variaveis Gmail presentes: "
                + (", ".join(presentes) or "nenhuma"))
            if ausentes:
                self.stdout.write(
                    "Variaveis Gmail ausentes: "
                    + ", ".join(ausentes))
        if not remetente:
            raise CommandError(
                "ERP_EMAIL_FROM nao configurado; nada foi enviado.")
        if not options.get("enviar"):
            self.stdout.write(
                "Simulacao: nada foi enviado. Para enviar o "
                "teste, repita com --enviar.")
            return
        agora = timezone.localtime().strftime("%d/%m/%Y %H:%M:%S")
        email = EmailMultiAlternatives(
            subject=f"Diagnostico de e-mail ERP Way ({agora})",
            body=(
                "Este e um e-mail de diagnostico do ERP Way.\n\n"
                "Se ele chegou, o caminho de envio esta provado "
                "ate esta caixa.\n"),
            from_email=remetente,
            to=[destino],
        )
        email.attach_alternative(
            "<p>Este e um e-mail de <strong>diagnostico</strong> "
            "do ERP Way.</p><p>Se ele chegou, o caminho de envio "
            "esta provado ate esta caixa.</p>",
            "text/html")
        conexao = get_connection(fail_silently=False)
        try:
            enviados = conexao.send_messages([email])
        except GmailApiErro as erro:
            # Mensagem ja nasce segura (HTTP/codigo, sem segredo).
            raise CommandError(f"Envio recusado: {erro}")
        except Exception as erro:
            # Outras excecoes podem citar endereco/servidor:
            # so a classe sai no terminal.
            raise CommandError(
                "Envio falhou "
                f"({type(erro).__name__}); detalhe so no log "
                "do servidor.")
        if not enviados:
            raise CommandError(
                "Backend nao confirmou o envio (0 mensagens).")
        self.stdout.write(f"Mensagens aceitas: {enviados}")
        for resultado in getattr(
                conexao, "ultimos_resultados", []) or []:
            self.stdout.write(
                "HTTP {http_status}; message_id "
                "{message_id_mascarado}; thread_id "
                "{thread}".format(
                    thread=resultado.get(
                        "thread_id_mascarado") or "-",
                    **resultado))
        self.stdout.write(
            "message_id presente = provedor aceitou. Chegada "
            "se confere na caixa de entrada e no spam do "
            "destinatario.")
