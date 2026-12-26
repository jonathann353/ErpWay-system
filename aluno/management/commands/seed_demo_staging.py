"""Seed de demonstracao para staging: academia fake, idempotente.

Cria (ou confirma) a academia "Academia Demonstracao" com
configuracao padrao, para o smoke de staging ter um tenant real
sem dado de pessoa. Nao cria usuario, senha nem convite: o acesso
continua pelo fluxo normal do dono (convite ao responsavel).

Travas: recusa em producao e recusa sem declaracao explicita de
ambiente nao-produtivo. Padrao e simulacao; aplicar exige a frase.

    python manage.py seed_demo_staging
    python manage.py seed_demo_staging --aplicar \\
        --confirmo "SEED DEMO STAGING"
"""

import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

FRASE_CONFIRMACAO = "SEED DEMO STAGING"
SLUG_DEMO = "academia-demonstracao"


class Command(BaseCommand):
    help = (
        "Cria a academia de demonstracao (fake) em staging. "
        "Padrao: simulacao; recusa em producao."
    )

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true")
        parser.add_argument("--confirmo", default="")
        parser.add_argument(
            "--database", default=None,
            help="Alias do banco (padrao: erp se configurado).")

    def handle(self, *args, **options):
        ambiente = getattr(settings, "ERP_AMBIENTE", "desenvolvimento")
        if ambiente == "producao":
            raise CommandError(
                "Recusado: seed demo nunca roda em producao.")
        if ambiente not in {"staging", "teste", "desenvolvimento"}:
            raise CommandError(
                f"Recusado: ERP_AMBIENTE={ambiente!r} desconhecido.")
        alias = options["database"] or (
            "erp" if "erp" in settings.DATABASES else "default")

        from aluno.models_plataforma import (
            Academia, ConfiguracaoAcademia)

        existente = Academia.objects.using(alias).filter(
            slug=SLUG_DEMO).first()
        if existente:
            self.stdout.write(
                f"Academia demo ja existe (id={existente.pk}, "
                f"status={existente.status}); nada a fazer.")
            return
        if not options["aplicar"]:
            self.stdout.write(self.style.WARNING(
                "Simulacao: criaria a academia demo "
                f"({SLUG_DEMO}) no alias {alias}, ambiente "
                f"{ambiente}. Para aplicar: --aplicar "
                f'--confirmo "{FRASE_CONFIRMACAO}"'))
            return
        if options["confirmo"] != FRASE_CONFIRMACAO:
            raise CommandError(
                "Recusado: frase de confirmacao ausente ou "
                "diferente; nada foi criado.")
        with transaction.atomic(using=alias):
            academia = Academia.objects.using(alias).create(
                nome="Academia Demonstracao",
                slug=SLUG_DEMO,
                nome_responsavel="Responsavel Demonstracao",
                email_responsavel="demo@exemplo.invalid",
                status=Academia.Status.TRIAL,
                plano_saas="demonstracao",
            )
            ConfiguracaoAcademia.objects.using(alias).create(
                academia=academia)
        self.stdout.write(self.style.SUCCESS(
            f"Academia demo criada (id={academia.pk}). "
            "Sem usuario/senha: acesso pelo convite do dono."))
