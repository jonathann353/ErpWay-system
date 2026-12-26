"""Reconciliacao Pix somente leitura (B06).

Lista contagens e ids mascarados de pendencias: intencoes que
nunca viraram Pix, pendentes sem QR e divergencias de webhook
auditadas. Nao grava nada, nao mostra dado pessoal nem id
inteiro. A correcao e manual e documentada em
``docs/pacote4-pix-corridas.md``: intencao orfa vencida e
reconciliada automaticamente na proxima tentativa de gerar o
Pix (busca pela referencia no provedor, adota ou libera com
prova); nao apague a linha no banco a mao. Divergencia se
resolve conferindo aluno/valor no painel do provedor.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.utils import timezone

from aluno.dominios.pagamentos import pix as pix_mod
from aluno.dominios.core.leituras_orm import (
    ALIAS_ERP, _valores, orm_configurado)
from aluno.models_espelho import PagamentoEspelho
from aluno.models_plataforma import AuditoriaPlataforma


class Command(BaseCommand):
    help = (
        "Reconciliacao Pix somente leitura: contagens e ids "
        "mascarados de intencoes/pendencias, sem gravar nada.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--horas", type=int, default=24,
            help="Idade minima da intencao para listar (padrao 24).")

    def handle(self, *args, **options):
        if not orm_configurado():
            raise CommandError(
                "Alias erp nao configurado: preencha ERP_DB_* no "
                ".env local. Nada foi lido nem gravado.")
        limite = timezone.now() - timedelta(
            hours=max(1, options["horas"]))
        try:
            # _valores: pre-0006 nao pede academia_id, que ainda
            # nao existe; o comando segue somente leitura.
            pagamentos = list(_valores(
                PagamentoEspelho.objects.using(ALIAS_ERP)
                .order_by("criado_em", "id"), PagamentoEspelho,
                ("id", "status", "mp_payment_id", "qr_code",
                 "criado_em", "academia_id")))
        except DatabaseError as exc:
            raise CommandError(
                "Falha ao ler pagamentos "
                f"({exc.__class__.__name__}). Nada foi gravado."
            ) from exc

        intencoes = [
            pg for pg in pagamentos
            if pix_mod.normalizar_status(pg["status"])
            == pix_mod.STATUS_INTENCAO]
        intencoes_velhas = [
            pg for pg in intencoes
            if pg["criado_em"] is None or pg["criado_em"] <= limite]
        pendentes_sem_qr = [
            pg for pg in pagamentos
            if pix_mod.eh_pendente(pg["status"]) and not pg["qr_code"]]
        aprovados_sem_data = []
        try:
            aprovados_sem_data = list(
                PagamentoEspelho.objects.using(ALIAS_ERP)
                .filter(status__in=pix_mod.STATUS_APROVADO,
                        data_pagamento__isnull=True)
                .values_list("mp_payment_id", flat=True)[:50])
        except DatabaseError:
            aprovados_sem_data = []
        divergencias = []
        try:
            divergencias = list(
                AuditoriaPlataforma.objects.using(ALIAS_ERP)
                .filter(acao="pix_webhook_divergente")
                .order_by("-criado_em")
                .values("entidade_id", "detalhes", "criado_em")[:50])
        except DatabaseError:
            divergencias = []

        self.stdout.write(
            f"Pagamentos lidos: {len(pagamentos)}; "
            f"intencoes abertas: {len(intencoes)} "
            f"(velhas: {len(intencoes_velhas)}); "
            f"pendentes sem QR: {len(pendentes_sem_qr)}; "
            f"aprovados sem data_pagamento: "
            f"{len(aprovados_sem_data)}; "
            f"divergencias auditadas: {len(divergencias)}.")
        for rotulo, linhas in (
                ("intencao velha", intencoes_velhas),
                ("pendente sem QR", pendentes_sem_qr)):
            for pg in linhas[:50]:
                self.stdout.write(
                    f"- {rotulo}: mp "
                    f"{pix_mod.mascarar_id(pg['mp_payment_id'])} "
                    f"academia {pg['academia_id']} "
                    f"criado_em {pg['criado_em']}")
        for mp_id in aprovados_sem_data:
            self.stdout.write(
                f"- aprovado sem data: mp {pix_mod.mascarar_id(mp_id)}")
        for divergencia in divergencias:
            motivo = (divergencia["detalhes"] or {}).get("motivo", "")
            self.stdout.write(
                f"- divergencia: mp {divergencia['entidade_id']} "
                f"motivo {motivo} em {divergencia['criado_em']}")
        self.stdout.write(self.style.SUCCESS(
            "Somente leitura: nada foi gravado. Intencao orfa "
            "reconcilia sozinha na proxima tentativa do aluno "
            "(docs/pacote4-pix-corridas.md)."))
