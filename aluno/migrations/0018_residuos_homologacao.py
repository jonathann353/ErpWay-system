"""Residuos M01/M10 da auditoria de homologacao.

Valida as constraints NOT VALID da 0016 (academia obrigatoria e
FKs compostas) somente se nao houver linha legada violando; se
houver, para com mensagem clara sem apagar nada. Cria uniques
case-insensitive de username/e-mail em auth_user (M10), parando
se ja existirem duplicados. PostgreSQL apenas; reverso noop.
"""

from django.db import migrations


TABELAS_TENANT = (
    "aluno", "instrutor", "planos", "pagamentos", "notificacoes",
    "aulas_experimentais", "treino", "exercicio",
    "avaliacao_fisica",
)


def aplicar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for tabela in TABELAS_TENANT:
            cursor.execute("SELECT to_regclass(%s)", [tabela])
            if cursor.fetchone()[0] is None:
                continue
            cursor.execute(
                f'SELECT count(*) FROM "{tabela}" '
                "WHERE academia_id IS NULL")
            nulos = cursor.fetchone()[0]
            if nulos:
                raise RuntimeError(
                    f"{tabela} tem {nulos} registro(s) sem "
                    "academia_id; faca o backfill antes da 0018. "
                    "Nada foi apagado.")
        cursor.execute(
            "SELECT conname, conrelid::regclass::text "
            "FROM pg_constraint WHERE NOT convalidated "
            "AND connamespace = 'public'::regnamespace")
        for nome, tabela in cursor.fetchall():
            cursor.execute(
                f'ALTER TABLE {tabela} VALIDATE CONSTRAINT "{nome}"')
        for indice, expressao, condicao in (
            ("auth_user_username_iexact_uidx",
             "(lower(username))", None),
            ("auth_user_email_iexact_uidx",
             "(lower(email))", "email <> ''"),
        ):
            sql = (f"CREATE UNIQUE INDEX IF NOT EXISTS {indice} "
                   f"ON auth_user {expressao}")
            if condicao:
                sql += f" WHERE {condicao}"
            cursor.execute(sql)


class Migration(migrations.Migration):
    dependencies = [("aluno", "0017_cobranca_saas")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
