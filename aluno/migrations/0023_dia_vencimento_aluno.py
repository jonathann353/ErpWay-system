# Dia de vencimento proprio do aluno, junto do plano.
#
# A academia define o padrao (aniversario da matricula ou dia
# fixo); cada aluno pode ter o seu dia registrado pelo admin.
# Nulo = segue o padrao da academia, sem backfill inventado.
# Model espelho managed=False: estado registra o campo e o
# PostgreSQL recebe o SQL revisado. Antes de aplicar, o codigo
# nao seleciona nem grava a coluna e recusa dia preenchido com
# aviso (nunca perde em silencio). Aplicar e passo separado:
# ritual de migrations, sempre ``migrate aluno --database=erp``.

from django.db import migrations, models


def aplicar(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE aluno ADD COLUMN IF NOT EXISTS "
            "dia_vencimento smallint")
        cursor.execute(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_constraint "
            "WHERE conname = 'aluno_dia_vencimento_entre_1_e_31') "
            "THEN ALTER TABLE aluno ADD CONSTRAINT "
            "aluno_dia_vencimento_entre_1_e_31 CHECK "
            "(dia_vencimento IS NULL OR "
            "(dia_vencimento >= 1 AND dia_vencimento <= 31)); "
            "END IF; END $$")


def reverter(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE aluno DROP CONSTRAINT IF EXISTS "
            "aluno_dia_vencimento_entre_1_e_31")
        cursor.execute(
            "ALTER TABLE aluno DROP COLUMN IF EXISTS "
            "dia_vencimento")


class Migration(migrations.Migration):

    dependencies = [
        ("aluno", "0022_aparelho_push"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="alunoespelho",
                    name="dia_vencimento",
                    field=models.PositiveSmallIntegerField(
                        blank=True, null=True),
                ),
            ],
            database_operations=[
                migrations.RunPython(aplicar, reverter),
            ],
        ),
    ]
