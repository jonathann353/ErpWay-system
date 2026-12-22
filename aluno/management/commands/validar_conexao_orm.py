"""Valida a conexao ORM somente leitura, sem mostrar segredo nem dados."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections


TABELAS_ESPERADAS = (
    "aluno",
    "instrutor",
    "treino",
    "exercicio",
    "avaliacao_fisica",
    "planos",
    "pagamentos",
    "auth_user",
    "aulas_experimentais",
    "notificacoes",
)


class Command(BaseCommand):
    help = "Valida o alias erp com SELECT somente leitura, sem exibir dados."

    def handle(self, *args, **options):
        if not getattr(settings, "ERP_ORM_CONFIGURADO", False):
            raise CommandError(
                "Conexao ORM nao configurada: preencha ERP_DB_HOST, "
                "ERP_DB_NAME, ERP_DB_USER e ERP_DB_PASSWORD no .env local."
            )

        conexao = connections["erp"]
        try:
            with conexao.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SELECT 1")
                cursor.fetchone()
                cursor.execute(
                    """
                    SELECT count(*)
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name = ANY(%s)
                    """,
                    [list(TABELAS_ESPERADAS)],
                )
                encontradas = cursor.fetchone()[0]
        except Exception as exc:
            raise CommandError(
                "Falha ao validar a conexao ORM "
                f"({exc.__class__.__name__}). Confira host, porta, "
                "usuario, senha e SSL no .env local."
            ) from exc
        finally:
            conexao.close()

        if encontradas != len(TABELAS_ESPERADAS):
            raise CommandError(
                "Conexao OK, mas tabelas vivas encontradas: "
                f"{encontradas} de {len(TABELAS_ESPERADAS)}."
            )
        self.stdout.write(
            self.style.SUCCESS(
                "Conexao ORM somente leitura OK: "
                f"{encontradas} tabelas vivas encontradas."
            )
        )
