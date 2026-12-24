# Validade da avaliacao fisica (treino ja tinha data_final).
#
# Model espelho managed=False: estado registra o campo e o
# PostgreSQL recebe o SQL revisado. Antes de aplicar, o codigo
# nao seleciona a coluna e recusa salvar avaliacao com validade
# preenchida com aviso (nunca perde em silencio). Aplicar e passo
# separado: backup conferido, plano e autorizacao, sempre
# ``migrate aluno --database=erp``.

from django.db import migrations, models


def aplicar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE avaliacao_fisica ADD COLUMN IF NOT EXISTS "
            "validade_ate date")


def reverter(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE avaliacao_fisica "
            "DROP COLUMN IF EXISTS validade_ate")


class Migration(migrations.Migration):

    dependencies = [
        ("aluno", "0010_sobrenome_instrutor"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="avaliacaofisicaespelho",
                    name="validade_ate",
                    field=models.DateField(blank=True, null=True),
                ),
            ],
            database_operations=[
                migrations.RunPython(aplicar, reverter),
            ],
        ),
    ]
