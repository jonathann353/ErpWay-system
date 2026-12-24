# B01: academia_id no dominio (isolamento entre academias).
#
# Colunas nullable na transicao: registro legado fica nulo ate o
# backfill explicito (comando backfill_academia_legado). NOT NULL
# e migration posterior, depois do backfill conferido.
# Os models espelho sao managed=False: o estado registra os
# campos, e o banco (PostgreSQL) recebe o SQL revisado abaixo.
# Em SQLite de teste o SQL de dominio nao roda (tabelas espelho
# nascem dos models nas classes que precisam delas).

import django.db.models.deletion
from django.db import migrations, models

TABELAS_DOMINIO = (
    "aluno",
    "instrutor",
    "planos",
    "pagamentos",
    "notificacoes",
    "aulas_experimentais",
    "treino",
    "exercicio",
    "avaliacao_fisica",
)
TABELAS_ORIGEM = ("aluno", "instrutor", "planos")


def _sql_dominio():
    comandos = []
    for tabela in TABELAS_DOMINIO:
        comandos.append(
            f"ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS "
            "academia_id bigint")
        comandos.append(
            f"ALTER TABLE {tabela} ADD CONSTRAINT "
            f"{tabela}_academia_fk FOREIGN KEY (academia_id) "
            "REFERENCES plataforma_academia(id) ON DELETE RESTRICT")
        comandos.append(
            f"CREATE INDEX IF NOT EXISTS {tabela}_academia_idx "
            f"ON {tabela} (academia_id)")
    for tabela in TABELAS_ORIGEM:
        comandos.append(
            f"ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS "
            "codigo_origem varchar(80)")
        comandos.append(
            f"ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS "
            "lote_importacao_id bigint")
        comandos.append(
            f"CREATE UNIQUE INDEX IF NOT EXISTS "
            f"{tabela}_origem_unico_por_academia "
            f"ON {tabela} (academia_id, codigo_origem) "
            "WHERE codigo_origem IS NOT NULL")
    return comandos


def _sql_dominio_reverso():
    comandos = []
    for tabela in TABELAS_ORIGEM:
        comandos.append(
            f"DROP INDEX IF EXISTS "
            f"{tabela}_origem_unico_por_academia")
        comandos.append(
            f"ALTER TABLE {tabela} DROP COLUMN IF EXISTS "
            "lote_importacao_id")
        comandos.append(
            f"ALTER TABLE {tabela} DROP COLUMN IF EXISTS "
            "codigo_origem")
    for tabela in TABELAS_DOMINIO:
        comandos.append(
            f"DROP INDEX IF EXISTS {tabela}_academia_idx")
        comandos.append(
            f"ALTER TABLE {tabela} DROP CONSTRAINT IF EXISTS "
            f"{tabela}_academia_fk")
        comandos.append(
            f"ALTER TABLE {tabela} DROP COLUMN IF EXISTS "
            "academia_id")
    return comandos


def aplicar_dominio(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for comando in _sql_dominio():
            cursor.execute(comando)


def reverter_dominio(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for comando in _sql_dominio_reverso():
            cursor.execute(comando)


def _campo_tenant():
    return models.BigIntegerField(blank=True, null=True)


def _campos_origem():
    return [
        ("codigo_origem",
         models.CharField(blank=True, max_length=80, null=True)),
        ("lote_importacao_id",
         models.BigIntegerField(blank=True, null=True)),
    ]


class Migration(migrations.Migration):

    dependencies = [
        ("aluno", "0005_convite_primeiro_acesso"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="conviteprimeiroacesso",
                    name="academia",
                    field=models.ForeignKey(
                        blank=True, null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="convites_primeiro_acesso",
                        to="aluno.academia"),
                ),
                migrations.AddField(
                    model_name="alunoespelho", name="academia_id",
                    field=_campo_tenant()),
                migrations.AddField(
                    model_name="instrutorespelho", name="academia_id",
                    field=_campo_tenant()),
                migrations.AddField(
                    model_name="planoespelho", name="academia_id",
                    field=_campo_tenant()),
                migrations.AddField(
                    model_name="pagamentoespelho", name="academia_id",
                    field=_campo_tenant()),
                migrations.AddField(
                    model_name="notificacaoespelho", name="academia_id",
                    field=_campo_tenant()),
                migrations.AddField(
                    model_name="aulaexperimentalespelho",
                    name="academia_id", field=_campo_tenant()),
                migrations.AddField(
                    model_name="treinoespelho", name="academia_id",
                    field=_campo_tenant()),
                migrations.AddField(
                    model_name="exercicioespelho", name="academia_id",
                    field=_campo_tenant()),
                migrations.AddField(
                    model_name="avaliacaofisicaespelho",
                    name="academia_id", field=_campo_tenant()),
                *[
                    migrations.AddField(
                        model_name=modelo, name=nome, field=campo)
                    for modelo in ("alunoespelho", "instrutorespelho",
                                   "planoespelho")
                    for nome, campo in _campos_origem()
                ],
            ],
            database_operations=[
                migrations.AddField(
                    model_name="conviteprimeiroacesso",
                    name="academia",
                    field=models.ForeignKey(
                        blank=True, null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="convites_primeiro_acesso",
                        to="aluno.academia"),
                ),
                migrations.RunPython(
                    aplicar_dominio, reverter_dominio),
            ],
        ),
    ]
