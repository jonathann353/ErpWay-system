# Funil da aula experimental: presenca/falta auditada e
# conversao do visitante em aluno com vinculo aula -> aluno.
#
# Model espelho managed=False: estado registra os campos e o
# PostgreSQL recebe o SQL revisado. Antes de aplicar, presenca/
# falta ja funciona pela coluna status existente e a conversao
# e recusada com aviso (nunca cria aluno sem vinculo). Aplicar
# e passo separado: backup conferido, plano e autorizacao,
# sempre ``migrate aluno --database=erp``.

from django.db import migrations, models


def aplicar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE aulas_experimentais "
            "ADD COLUMN IF NOT EXISTS cod_aluno_convertido bigint, "
            "ADD COLUMN IF NOT EXISTS presenca_registrada_em "
            "timestamptz, "
            "ADD COLUMN IF NOT EXISTS presenca_registrada_por text, "
            "ADD COLUMN IF NOT EXISTS convertida_em timestamptz")


def reverter(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE aulas_experimentais "
            "DROP COLUMN IF EXISTS cod_aluno_convertido, "
            "DROP COLUMN IF EXISTS presenca_registrada_em, "
            "DROP COLUMN IF EXISTS presenca_registrada_por, "
            "DROP COLUMN IF EXISTS convertida_em")


class Migration(migrations.Migration):

    dependencies = [
        ("aluno", "0011_validade_avaliacao"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="aulaexperimentalespelho",
                    name="cod_aluno_convertido",
                    field=models.BigIntegerField(blank=True, null=True),
                ),
                migrations.AddField(
                    model_name="aulaexperimentalespelho",
                    name="presenca_registrada_em",
                    field=models.DateTimeField(blank=True, null=True),
                ),
                migrations.AddField(
                    model_name="aulaexperimentalespelho",
                    name="presenca_registrada_por",
                    field=models.TextField(blank=True, null=True),
                ),
                migrations.AddField(
                    model_name="aulaexperimentalespelho",
                    name="convertida_em",
                    field=models.DateTimeField(blank=True, null=True),
                ),
            ],
            database_operations=[
                migrations.RunPython(aplicar, reverter),
            ],
        ),
    ]
