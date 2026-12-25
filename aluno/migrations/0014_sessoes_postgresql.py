# Sessões no PostgreSQL erp (C01 da auditoria de homologação):
# cria django_session no alias erp para login sobreviver a
# restart e ser compartilhado entre workers, sem SQLite efêmero.
# IF NOT EXISTS: em bancos onde a tabela interna já nasceu, a
# migration só registra. Aplicar é passo separado: backup
# conferido, plano e autorização, sempre
# ``migrate aluno --database=erp``. Pré-migration o backend de
# sessão degrada para cookie assinado (erpway/session_backend).

from django.db import migrations


def criar_tabela_sessoes(apps, schema_editor):
    conexao = schema_editor.connection
    if conexao.vendor == "postgresql":
        tipo_expiracao = "timestamptz"
    else:
        tipo_expiracao = "datetime"
    with conexao.cursor() as cursor:
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS django_session ("
            "session_key varchar(40) NOT NULL PRIMARY KEY, "
            "session_data text NOT NULL, "
            f"expire_date {tipo_expiracao} NOT NULL)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS django_session_expire_idx "
            "ON django_session (expire_date)"
        )


def remover_tabela_sessoes(apps, schema_editor):
    # Reverso destrutivo de propósito só em rollback manual:
    # apagar sessões desloga todo mundo, nada além disso.
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("DROP TABLE IF EXISTS django_session")


class Migration(migrations.Migration):

    dependencies = [
        ('aluno', '0013_foto_logo_imagens'),
        # Em banco novo a tabela nasce pela migration interna;
        # no erp ela ja esta registrada e esta so confirma.
        ('sessions', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(
            criar_tabela_sessoes, remover_tabela_sessoes),
    ]
