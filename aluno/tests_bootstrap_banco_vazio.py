"""Bootstrap de banco vazio: mocks, sem banco real.

A prova de ponta a ponta roda em PostgreSQL descartavel fora da
suite (banco vazio -> ja_aplicadas, 15/15, RLS, trigger de IMC,
recusa de segunda execucao); aqui ficam as travas do comando.
"""

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from aluno.management.commands import bootstrap_banco_vazio as boot

DATABASES_ERP = {
    "default": {"ENGINE": "django.db.backends.sqlite3",
                "NAME": ":memory:"},
    "erp": {"ENGINE": "django.db.backends.postgresql",
            "NAME": "staging", "HOST": "db.exemplo.invalid",
            "USER": "postgres", "PASSWORD": "x", "PORT": "5432"},
}


class CursorFalso:
    def __init__(self, objetos=(), tabelas=()):
        self.objetos = list(objetos)
        self.tabelas = list(tabelas)
        self.executados = []
        self._resultado = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        self.executados.append(sql)
        if "pg_class" in sql:
            self._resultado = [(o,) for o in self.objetos]
        elif "pg_tables" in sql:
            self._resultado = [(t,) for t in self.tabelas]
        else:
            self._resultado = []

    def fetchall(self):
        return self._resultado


class ConexaoFalsa:
    vendor = "postgresql"

    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor


def rodar(cursor, **kwargs):
    saida = StringIO()
    with override_settings(DATABASES=DATABASES_ERP), \
            mock.patch.object(boot, "connections",
                              {"erp": ConexaoFalsa(cursor)}):
        call_command("bootstrap_banco_vazio", stdout=saida, **kwargs)
    return saida.getvalue()


class BootstrapTravasTests(SimpleTestCase):
    def test_sem_alias_erp_recusa(self):
        with override_settings(DATABASES={
                "default": DATABASES_ERP["default"]}):
            with self.assertRaises(CommandError):
                call_command("bootstrap_banco_vazio",
                             stdout=StringIO())

    def test_simulacao_padrao_nao_grava(self):
        cursor = CursorFalso()
        with mock.patch.object(boot, "call_command") as migrar, \
                mock.patch("builtins.input") as entrada:
            texto = rodar(cursor)
        migrar.assert_not_called()
        entrada.assert_not_called()
        self.assertIn("Simulacao: nada foi gravado", texto)
        self.assertIn(boot.FRASE_CONFIRMACAO, texto)
        self.assertFalse(any(
            "CREATE TABLE" in sql for sql in cursor.executados))

    def test_banco_com_objeto_recusa_inteiro(self):
        cursor = CursorFalso(objetos=["aluno", "auth_user"])
        with self.assertRaises(CommandError) as ctx:
            rodar(cursor)
        self.assertIn("nao esta vazio", str(ctx.exception))
        self.assertIn("ritual_migrations", str(ctx.exception))
        self.assertFalse(any(
            "CREATE" in sql for sql in cursor.executados))

    def test_frase_errada_cancela_sem_gravar(self):
        cursor = CursorFalso()
        with mock.patch("builtins.input", return_value="sim"), \
                mock.patch.object(boot, "call_command") as migrar:
            with self.assertRaises(CommandError):
                rodar(cursor, aplicar=True)
        migrar.assert_not_called()
        self.assertFalse(any(
            "CREATE TABLE" in sql for sql in cursor.executados))

    def test_aplicar_cria_base_migra_rls_e_pos_checa(self):
        cursor = CursorFalso(tabelas=["aluno", "auth_user"])
        estado = {
            "cenario": "ja_aplicadas", "motivos": [],
            "registros": {("aluno", str(i)) for i in range(34)},
            "pendentes": [],
            "tabelas_plataforma_presentes": 15,
            "tabelas_plataforma_total": 15,
        }
        atomico = mock.MagicMock()
        atomico.return_value.__enter__ = mock.Mock(return_value=None)
        atomico.return_value.__exit__ = mock.Mock(return_value=False)
        with mock.patch("builtins.input",
                        return_value=boot.FRASE_CONFIRMACAO), \
                mock.patch.object(boot, "call_command") as migrar, \
                mock.patch.object(boot, "coletar_estado",
                                  return_value=estado), \
                mock.patch.object(boot.transaction, "atomic",
                                  atomico):
            texto = rodar(cursor, aplicar=True)
        migrar.assert_called_once_with(
            "migrate", database="erp", interactive=False,
            verbosity=1)
        criadas = [sql for sql in cursor.executados
                   if "CREATE TABLE" in sql]
        self.assertEqual(len(criadas), 9)
        rls = [sql for sql in cursor.executados
               if "ENABLE ROW LEVEL SECURITY" in sql]
        self.assertEqual(len(rls), 2)
        self.assertIn("ja_aplicadas", texto)
        self.assertIn("15 de 15", texto)

    def test_pos_checagem_divergente_nao_finge_sucesso(self):
        cursor = CursorFalso(tabelas=["aluno"])
        estado = {
            "cenario": "parar", "motivos": ["pela metade"],
            "registros": set(), "pendentes": ["0016_x"],
            "tabelas_plataforma_presentes": 14,
            "tabelas_plataforma_total": 15,
        }
        atomico = mock.MagicMock()
        atomico.return_value.__enter__ = mock.Mock(return_value=None)
        atomico.return_value.__exit__ = mock.Mock(return_value=False)
        with mock.patch("builtins.input",
                        return_value=boot.FRASE_CONFIRMACAO), \
                mock.patch.object(boot, "call_command"), \
                mock.patch.object(boot, "coletar_estado",
                                  return_value=estado), \
                mock.patch.object(boot.transaction, "atomic",
                                  atomico):
            with self.assertRaises(CommandError) as ctx:
                rodar(cursor, aplicar=True)
        self.assertIn("pela metade", str(ctx.exception))
        self.assertIn("nao rode de novo", str(ctx.exception))

    def test_ddl_base_sem_colunas_das_migrations(self):
        ddl = "\n".join(boot.DDL_BASE)
        # Quem cria e a migration, nao o bootstrap: duplicar aqui
        # quebraria a ordem 0006/0010/0011/0012.
        self.assertNotIn("academia_id", ddl)
        self.assertNotIn("validade_ate", ddl)
        self.assertNotIn("cod_aluno_convertido", ddl)
        self.assertEqual(
            ddl.count("CREATE TABLE"), len(boot.TABELAS_BASE))
        for tabela in boot.TABELAS_BASE:
            self.assertIn(f"CREATE TABLE {tabela} (", ddl)
        # Sem dado nem segredo na estrutura base.
        self.assertNotIn("INSERT INTO", ddl.upper())
