"""Backfill do legado para uma academia (B01).

Registros de dominio com ``academia_id`` nulo sao o legado
anterior ao isolamento: admin vinculado nao os enxerga. Este
comando atribui esse legado a UMA academia nomeada, depois de
backup conferido e com a migration 0006 aplicada.

Padrao e dry-run: so contagens, nada gravado, nenhum dado
pessoal na saida. Aplicar exige ``--aplicar --academia-id N``
explicito. Transacional e idempotente: rodar de novo nao muda
nada, porque so linhas ainda nulas sao tocadas. Convites de
primeiro acesso pendentes sem academia acompanham o registro.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from aluno.models_espelho import (
    AlunoEspelho,
    AulaExperimentalEspelho,
    AvaliacaoFisicaEspelho,
    ExercicioEspelho,
    InstrutorEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    PlanoEspelho,
    TreinoEspelho,
)
from aluno.models_plataforma import Academia, ConvitePrimeiroAcesso

MODELOS = (
    ("aluno", AlunoEspelho),
    ("instrutor", InstrutorEspelho),
    ("planos", PlanoEspelho),
    ("pagamentos", PagamentoEspelho),
    ("notificacoes", NotificacaoEspelho),
    ("aulas_experimentais", AulaExperimentalEspelho),
    ("treino", TreinoEspelho),
    ("exercicio", ExercicioEspelho),
    ("avaliacao_fisica", AvaliacaoFisicaEspelho),
)


def _alias():
    from django.conf import settings

    return "erp" if "erp" in settings.DATABASES else "default"


class Command(BaseCommand):
    help = (
        "Atribui registros legados (academia_id nulo) a uma "
        "academia. Sem --aplicar e dry-run: so contagens.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--academia-id", type=int, required=True,
            help="Id da academia destino na area do dono.")
        parser.add_argument(
            "--aplicar", action="store_true",
            help="Grava de verdade. Sem isto, so conta.")

    def handle(self, *args, **options):
        alias = _alias()
        academia_id = options["academia_id"]
        academia = (Academia.objects.using(alias)
                    .filter(pk=academia_id).first())
        if academia is None:
            raise CommandError(
                f"Academia {academia_id} nao encontrada. "
                "Nada foi gravado.")
        # Coluna precisa existir (0006 aplicada) para contar.
        conexao = connections[alias]
        try:
            with conexao.cursor() as cursor:
                colunas = {
                    campo.name for campo in
                    conexao.introspection.get_table_description(
                        cursor, "aluno")}
        except Exception as exc:
            raise CommandError(
                "Nao foi possivel conferir o schema "
                f"({exc.__class__.__name__}). Nada foi gravado."
            ) from exc
        if "academia_id" not in colunas:
            raise CommandError(
                "Coluna academia_id ausente: aplique a migration "
                "0006 antes do backfill. Nada foi gravado.")

        contagens = {}
        for nome, modelo in MODELOS:
            contagens[nome] = (
                modelo.objects.using(alias)
                .filter(academia_id__isnull=True).count())
        contagens["convite_primeiro_acesso"] = (
            ConvitePrimeiroAcesso.objects.using(alias)
            .filter(academia__isnull=True).count())
        total = sum(contagens.values())
        for nome, quantidade in contagens.items():
            self.stdout.write(f"{nome}: {quantidade} legado(s)")
        if not options["aplicar"]:
            self.stdout.write(
                f"Dry-run: {total} registro(s) iriam para a "
                f"academia {academia_id}. Nada foi gravado. "
                "Confira o backup e rode com --aplicar.")
            return
        with transaction.atomic(using=alias):
            for nome, modelo in MODELOS:
                modelo.objects.using(alias).filter(
                    academia_id__isnull=True).update(
                    academia_id=academia_id)
            ConvitePrimeiroAcesso.objects.using(alias).filter(
                academia__isnull=True).update(
                academia_id=academia_id)
        self.stdout.write(self.style.SUCCESS(
            f"Backfill aplicado: {total} registro(s) agora sao "
            f"da academia {academia_id}. Rodar de novo nao muda "
            "nada."))
