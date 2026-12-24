"""Provas do comando excluir_tabelas_legadas.

Simulacao nao exclui, confirmacao errada e falta de backup recusam,
ambiente que nao e de teste recusa, dependencia externa bloqueia sem
excluir nada, e aplicar exclui so as legadas preservando contas e
migrations.
"""

from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings

from aluno.management.commands.excluir_tabelas_legadas import (
    FRASE_CONFIRMACAO, TABELAS_LEGADAS, VIEWS_LEGADAS)


@override_settings(DEBUG=True)
class ExcluirTabelasLegadasTests(TestCase):
    def setUp(self):
        User.objects.create_user("dono-teste", password="x")
        with connection.cursor() as cursor:
            for tabela in TABELAS_LEGADAS:
                cursor.execute(
                    f'CREATE TABLE "{tabela}" (id integer PRIMARY KEY)')
                cursor.execute(
                    f'INSERT INTO "{tabela}" (id) VALUES (1)')
            cursor.execute(
                'CREATE VIEW "vw_agendamentos_completo" AS '
                'SELECT id FROM "agendamentos"')
            cursor.execute(
                'CREATE VIEW "vw_agendamentos_mobile" AS '
                'SELECT id FROM "vw_agendamentos_completo"')
            cursor.execute(
                'CREATE VIEW "vw_calendario_agendamentos" AS '
                'SELECT id FROM "vw_agendamentos_completo"')

    def tearDown(self):
        with connection.cursor() as cursor:
            cursor.execute(
                'DROP VIEW IF EXISTS "vw_dependente_teste"')
            cursor.execute(
                'DROP VIEW IF EXISTS "vw_outra_teste"')
            cursor.execute(
                'DROP VIEW IF EXISTS "vw_agendamentos_mobile"')
            cursor.execute(
                'DROP VIEW IF EXISTS "vw_calendario_agendamentos"')
            cursor.execute(
                'DROP VIEW IF EXISTS "vw_agendamentos_completo"')
            for tabela in TABELAS_LEGADAS + ("dependente_teste",):
                cursor.execute(f'DROP TABLE IF EXISTS "{tabela}"')

    def _existentes(self):
        return set(connection.introspection.table_names())

    def _aplicar(self, **extra):
        opcoes = dict(database="default", aplicar=True,
                      backup_conferido=True,
                      confirmo=FRASE_CONFIRMACAO, stdout=StringIO())
        opcoes.update(extra)
        return call_command("excluir_tabelas_legadas", **opcoes)

    def test_simulacao_conta_e_nao_exclui(self):
        saida = StringIO()
        call_command("excluir_tabelas_legadas", database="default",
                     stdout=saida)
        texto = saida.getvalue()
        self.assertIn("Simulacao: nada foi excluido", texto)
        for tabela in TABELAS_LEGADAS:
            self.assertIn(f"{tabela}: 1 registro(s)", texto)
            self.assertIn(tabela, self._existentes())
        for view in VIEWS_LEGADAS:
            self.assertIn(f"{view}: view legada", texto)
        self.assertNotIn("Dependencia externa", texto)

    def test_confirmacao_errada_recusa_sem_excluir(self):
        with self.assertRaises(CommandError):
            self._aplicar(confirmo="excluir legadas")
        for tabela in TABELAS_LEGADAS:
            self.assertIn(tabela, self._existentes())

    def test_sem_backup_conferido_recusa(self):
        with self.assertRaises(CommandError):
            self._aplicar(backup_conferido=False)
        for tabela in TABELAS_LEGADAS:
            self.assertIn(tabela, self._existentes())

    @override_settings(DEBUG=False)
    def test_fora_de_ambiente_teste_recusa(self):
        with self.assertRaises(CommandError):
            call_command("excluir_tabelas_legadas", database="default",
                         stdout=StringIO())
        for tabela in TABELAS_LEGADAS:
            self.assertIn(tabela, self._existentes())

    def test_dependencia_externa_bloqueia_sem_excluir(self):
        with connection.cursor() as cursor:
            cursor.execute(
                'CREATE TABLE "dependente_teste" (id integer '
                'PRIMARY KEY, administrativo_id integer REFERENCES '
                '"administrativo" (id))')
        with self.assertRaises(CommandError):
            self._aplicar()
        for tabela in TABELAS_LEGADAS:
            self.assertIn(tabela, self._existentes())

    def test_aplicar_exclui_so_as_legadas(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM django_migrations")
            migrations_antes = cursor.fetchone()[0]
        saida = StringIO()
        self._aplicar(stdout=saida)
        self.assertIn("Tabelas e views legadas excluidas", saida.getvalue())
        existentes = self._existentes()
        for tabela in TABELAS_LEGADAS:
            self.assertNotIn(tabela, existentes)
        with connection.cursor() as cursor:
            marcas = ", ".join(["%s"] * len(VIEWS_LEGADAS))
            cursor.execute(
                "SELECT COUNT(*) FROM sqlite_master "
                "WHERE type = 'view' "
                f"AND name IN ({marcas})",
                list(VIEWS_LEGADAS))
            self.assertEqual(cursor.fetchone()[0], 0)
        self.assertEqual(User.objects.count(), 1)
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM django_migrations")
            self.assertEqual(cursor.fetchone()[0], migrations_antes)

    def test_aplicar_sem_legadas_nao_faz_nada(self):
        self._aplicar()
        saida = StringIO()
        self._aplicar(stdout=saida)
        self.assertIn("nada a excluir", saida.getvalue())
        self.assertEqual(User.objects.count(), 1)


    def test_outra_view_usando_legada_bloqueia(self):
        with connection.cursor() as cursor:
            cursor.execute(
                'CREATE VIEW "vw_outra_teste" AS '
                'SELECT id FROM "administrativo"')
        with self.assertRaises(CommandError):
            self._aplicar()
        for tabela in TABELAS_LEGADAS:
            self.assertIn(tabela, self._existentes())

    def test_dependente_da_view_conhecida_bloqueia(self):
        with connection.cursor() as cursor:
            cursor.execute(
                'CREATE VIEW "vw_dependente_teste" AS '
                'SELECT id FROM "vw_agendamentos_completo"')
        with self.assertRaises(CommandError):
            self._aplicar()
        for tabela in TABELAS_LEGADAS:
            self.assertIn(tabela, self._existentes())

    def test_dependente_da_view_mobile_bloqueia(self):
        with connection.cursor() as cursor:
            cursor.execute(
                'CREATE VIEW "vw_dependente_teste" AS '
                'SELECT id FROM "vw_agendamentos_mobile"')
        with self.assertRaises(CommandError):
            self._aplicar()
        for tabela in TABELAS_LEGADAS:
            self.assertIn(tabela, self._existentes())

    def test_view_ausente_e_tolerada(self):
        with connection.cursor() as cursor:
            cursor.execute(
                'DROP VIEW "vw_agendamentos_mobile"')
            cursor.execute(
                'DROP VIEW "vw_calendario_agendamentos"')
            cursor.execute(
                'DROP VIEW "vw_agendamentos_completo"')
        saida = StringIO()
        call_command("excluir_tabelas_legadas", database="default",
                     stdout=saida)
        self.assertIn("Views legadas ja ausentes", saida.getvalue())
        self._aplicar()
        for tabela in TABELAS_LEGADAS:
            self.assertNotIn(tabela, self._existentes())
