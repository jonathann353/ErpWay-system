"""Cria a conta separada do dono da plataforma.

Uso (na maquina do dono, sem colar senha em chat):

    python manage.py criar_dono_plataforma

Pede username, e-mail e senha por getpass (senha nao aparece no
terminal), valida a forca com os validadores do Django, recusa
username ja existente e grava em ``auth_user`` pelo caminho
ORM/fallback existente, com ``is_superuser=False`` e
``is_staff=False``: o papel de dono vem da allowlist
``ERP_PLATFORM_OWNER_USERNAMES`` no .env local, nao de privilegio
de academia. Senha e hash nunca sao impressos.
"""

import getpass
from datetime import datetime

from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from aluno.dominios.contas import autenticacao


class Command(BaseCommand):
    help = ("Cria a conta separada do dono da plataforma "
            "(nao superusuario, nao staff).")

    def add_arguments(self, parser):
        parser.add_argument("--username", default="")
        parser.add_argument("--email", default="")

    def handle(self, *args, **options):
        username = (options["username"] or
                    input("Username do dono: ")).strip()
        email = (options["email"] or
                 input("E-mail do dono: ")).strip()
        if not username:
            raise CommandError("Username vazio: nada foi criado.")
        try:
            validate_email(email)
        except ValidationError:
            raise CommandError("E-mail invalido: nada foi criado.")

        try:
            existente = autenticacao.buscar_usuario(username)
        except Exception as exc:
            raise CommandError(
                "Nao foi possivel conferir auth_user "
                f"({exc.__class__.__name__}). Confira a conexao ORM "
                "(ERP_DB_* no .env) ou o Supabase e tente de novo; "
                "nada foi criado.") from exc
        if existente:
            raise CommandError(
                "Ja existe conta com esse username: nada foi criado. "
                "O dono usa conta separada da academia.")

        password = getpass.getpass("Senha do dono: ")
        confirmacao = getpass.getpass("Repita a senha: ")
        if password != confirmacao:
            raise CommandError("As senhas nao coincidem: nada foi criado.")
        try:
            validate_password(password)
        except ValidationError as exc:
            raise CommandError(
                "Senha fraca: " + " ".join(exc.messages) +
                " Nada foi criado.")

        try:
            autenticacao.criar_usuario({
                "username": username,
                "email": email,
                "password": make_password(password),
                "is_superuser": False,
                "is_staff": False,
                "is_active": True,
                "first_name": "",
                "last_name": "",
                "date_joined": datetime.now().isoformat(),
            })
        except Exception as exc:
            raise CommandError(
                "Nao foi possivel criar a conta "
                f"({exc.__class__.__name__}). Confira a conexao com o "
                "banco e tente de novo.") from exc

        self.stdout.write(self.style.SUCCESS(
            f"Conta do dono '{username}' criada "
            "(is_superuser=False, is_staff=False)."))
        if autenticacao.eh_dono_plataforma(username):
            self.stdout.write(
                "Username ja esta na allowlist. Acesse /dono/login/.")
        else:
            self.stdout.write(
                "Agora adicione o username a "
                "ERP_PLATFORM_OWNER_USERNAMES no .env local, "
                "reinicie o servidor e acesse /dono/login/.")
