# Sobrenome do instrutor (aluno ja tinha a coluna no DDL real).
#
# Model espelho managed=False: o estado registra o campo e o
# PostgreSQL recebe o SQL revisado. Antes de aplicar, o codigo
# nao seleciona nem grava a coluna e recusa sobrenome preenchido
# com aviso (nunca perde em silencio). Aplicar e passo separado:
# backup conferido, plano e autorizacao, sempre
# ``migrate aluno --database=erp``.

from django.db import migrations, models


def aplicar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE instrutor ADD COLUMN IF NOT EXISTS "
            "sobrenome text")


def reverter(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE instrutor DROP COLUMN IF EXISTS sobrenome")


class Migration(migrations.Migration):

    dependencies = [
        ("aluno", "0009_lgpd_consentimento_solicitacao"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="instrutorespelho",
                    name="sobrenome",
                    field=models.TextField(blank=True, null=True),
                ),
            ],
            database_operations=[
                migrations.RunPython(aplicar, reverter),
            ],
        ),
    ]
