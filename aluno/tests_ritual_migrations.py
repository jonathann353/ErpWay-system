"""Ritual de migrations automatizado: mocks, sem banco real."""

import hashlib
import os
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from aluno.management.commands import ritual_migrations as ritual
from aluno.management.commands.preparar_migrations_fase1 import (
    MIGRATIONS_ALUNO,
    TABELAS_PLATAFORMA,
)

PENDENTES = list(MIGRATIONS_ALUNO[13:])  # 0014 a 0017


def estado(cenario="pronto_0014", pendentes=None, motivos=None):
    pendentes = list(PENDENTES if pendentes is None else pendentes)
    presentes = (len(TABELAS_PLATAFORMA)
                 if cenario in ("ja_aplicadas", "pronto_0025")
                 else len(TABELAS_PLATAFORMA) - 2)
    return {
        "cenario": cenario,
        "motivos": motivos or [],
        "registros": {("aluno", n) for n in MIGRATIONS_ALUNO[:13]},
        "tabelas": set(),
        "colunas": {},
        "pendentes": pendentes,
        "migrations_aluno_disco": list(MIGRATIONS_ALUNO),
        "tabelas_plataforma_presentes": presentes,
        "tabelas_plataforma_total": len(TABELAS_PLATAFORMA),
    }


def rodar(**kwargs):
    saida = StringIO()
    call_command("ritual_migrations", stdout=saida, **kwargs)
    return saida.getvalue()


class RitualSimulacaoTests(SimpleTestCase):
    def test_simulacao_padrao_nao_grava_nem_aplica(self):
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado()) as coletar, \
                mock.patch.object(ritual, "criar_backup") as backup, \
                mock.patch.object(ritual, "aplicar_migrate") as migrar, \
                mock.patch("builtins.input") as entrada:
            texto = rodar()
        coletar.assert_called_once()
        backup.assert_not_called()
        migrar.assert_not_called()
        entrada.assert_not_called()
        self.assertIn("SIMULACAO", texto)
        self.assertIn("aluno.0014_sessoes_postgresql", texto)
        self.assertIn("aluno.0016_pacote7_dispositivo_integridade",
                      texto)
        self.assertIn(
            'Frase de confirmacao: "APLICAR MIGRATIONS '
            '0014 0015 0016 0017 0018 0019 0020 0021 0022 0023 0024 0025"', texto)
        self.assertIn("backups-erpway", texto)

    def test_pronto_0022_sobre_base_ja_aplicada_ate_0021(self):
        # Regressao: base 0001-0021 + 20/21 tabelas era classificada
        # ja_aplicadas e o ritual recusava a 0022 pendente.
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado(
                    "pronto_0022",
                    ["0022_aparelho_push",
                     "0023_dia_vencimento_aluno",
                     "0024_push_admin",
                     "0025_acesso_catracas"])):
            texto = rodar()
        self.assertIn("cenario pronto_0022", texto)
        self.assertIn("21 de 23", texto)
        self.assertIn("aluno.0022_aparelho_push", texto)
        self.assertIn(
            'Frase de confirmacao: "APLICAR MIGRATIONS 0022 0023 0024 0025"',
            texto)

    def test_pronto_0023_sobre_base_ja_aplicada_ate_0022(self):
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado(
                    "pronto_0023",
                    ["0023_dia_vencimento_aluno",
                     "0024_push_admin",
                     "0025_acesso_catracas"])):
            texto = rodar()
        self.assertIn("cenario pronto_0023", texto)
        self.assertIn("21 de 23", texto)
        self.assertIn("aluno.0023_dia_vencimento_aluno", texto)
        self.assertIn(
            'Frase de confirmacao: "APLICAR MIGRATIONS 0023 0024 0025"',
            texto)

    def test_pronto_0024_sobre_base_ja_aplicada_ate_0023(self):
        # Push do admin: base 0001-0023 + 21/21 tabelas so com
        # a 0024 pendente (constraint do aparelho de push).
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado(
                    "pronto_0024",
                    ["0024_push_admin",
                     "0025_acesso_catracas"])):
            texto = rodar()
        self.assertIn("cenario pronto_0024", texto)
        self.assertIn("21 de 23", texto)
        self.assertIn("aluno.0024_push_admin", texto)
        self.assertIn(
            'Frase de confirmacao: "APLICAR MIGRATIONS 0024 0025"',
            texto)

    def test_ja_aplicadas_nao_faz_nada_mesmo_com_aplicar(self):
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado("ja_aplicadas", [])), \
                mock.patch.object(ritual, "criar_backup") as backup, \
                mock.patch.object(ritual, "aplicar_migrate") as migrar:
            texto = rodar(aplicar=True)
        backup.assert_not_called()
        migrar.assert_not_called()
        self.assertIn("Nenhuma migration pendente", texto)

    def test_parar_e_registrar_internas_nao_entram(self):
        for cenario, motivos in (
                ("parar", ["tabelas pela metade"]),
                ("pronto_registrar_internas", [])):
            with mock.patch.object(
                    ritual, "coletar_estado",
                    return_value=estado(cenario, motivos=motivos)), \
                    mock.patch.object(
                        ritual, "criar_backup") as backup, \
                    mock.patch.object(
                        ritual, "aplicar_migrate") as migrar:
                with self.assertRaises(CommandError):
                    rodar(aplicar=True)
            backup.assert_not_called()
            migrar.assert_not_called()

    def test_pendentes_fora_da_sequencia_param(self):
        fora = [MIGRATIONS_ALUNO[13], MIGRATIONS_ALUNO[15]]
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado(pendentes=fora)):
            with self.assertRaises(CommandError):
                rodar(aplicar=True)

    def test_cenario_nao_casa_com_primeira_pendente(self):
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado(
                    "pronto_0015", list(MIGRATIONS_ALUNO[14:]))):
            # pronto_0015 com 0015/0016 casa: simulacao passa.
            texto = rodar()
        self.assertIn("SIMULACAO", texto)
        with mock.patch.object(
                ritual, "coletar_estado",
                return_value=estado("pronto_0016")):
            with self.assertRaises(CommandError):
                rodar()


class RitualAplicarTests(SimpleTestCase):
    def _mocks_felizes(self, tmp):
        destino = Path(tmp) / "backup-antes-migrations-x.dump"
        destino.write_bytes(b"dump")
        return destino

    def test_caminho_feliz_ordem_e_pos_checagem(self):
        with tempfile.TemporaryDirectory() as tmp:
            destino = self._mocks_felizes(tmp)
            ordem = []
            with mock.patch.object(
                    ritual, "coletar_estado",
                    side_effect=[estado(),
                                 estado("ja_aplicadas", [])]), \
                    mock.patch.object(
                        ritual, "criar_backup",
                        side_effect=lambda pasta:
                        ordem.append("backup") or destino), \
                    mock.patch.object(
                        ritual, "conferir_backup",
                        side_effect=lambda caminho: ordem.append(
                            "conferir") or {
                                "tamanho_bytes": 4,
                                "sha256": "abc",
                                "entradas": 10}), \
                    mock.patch(
                        "builtins.input",
                        side_effect=lambda prompt="":
                        ordem.append("confirmar")
                        or "APLICAR MIGRATIONS 0014 0015 0016 0017 0018 0019 0020 0021 0022 0023 0024 0025"), \
                    mock.patch.object(
                        ritual, "aplicar_migrate",
                        side_effect=lambda: ordem.append("migrate")):
                texto = rodar(aplicar=True, backup_dir=tmp)
        self.assertEqual(
            ordem, ["backup", "conferir", "confirmar", "migrate"])
        self.assertIn("sha256: abc", texto)
        self.assertIn("Pos-checagem: cenario ja_aplicadas", texto)
        self.assertIn("Ritual concluido", texto)

    def test_confirmacao_errada_nao_aplica(self):
        with tempfile.TemporaryDirectory() as tmp:
            destino = self._mocks_felizes(tmp)
            with mock.patch.object(
                    ritual, "coletar_estado", return_value=estado()), \
                    mock.patch.object(
                        ritual, "criar_backup",
                        return_value=destino), \
                    mock.patch.object(
                        ritual, "conferir_backup",
                        return_value={"tamanho_bytes": 4,
                                      "sha256": "abc",
                                      "entradas": 10}), \
                    mock.patch("builtins.input",
                               return_value="aplicar"), \
                    mock.patch.object(
                        ritual, "aplicar_migrate") as migrar:
                with self.assertRaises(CommandError):
                    rodar(aplicar=True, backup_dir=tmp)
        migrar.assert_not_called()

    def test_falha_backup_ou_conferencia_nao_aplica(self):
        for alvo in ("criar_backup", "conferir_backup"):
            with tempfile.TemporaryDirectory() as tmp:
                destino = self._mocks_felizes(tmp)
                patches = {
                    "criar_backup": mock.patch.object(
                        ritual, "criar_backup",
                        return_value=destino),
                    "conferir_backup": mock.patch.object(
                        ritual, "conferir_backup",
                        return_value={"tamanho_bytes": 4,
                                      "sha256": "abc",
                                      "entradas": 10}),
                }
                patches[alvo] = mock.patch.object(
                    ritual, alvo,
                    side_effect=CommandError("falhou"))
                with mock.patch.object(
                        ritual, "coletar_estado",
                        return_value=estado()), \
                        patches["criar_backup"], \
                        patches["conferir_backup"], \
                        mock.patch("builtins.input") as entrada, \
                        mock.patch.object(
                            ritual, "aplicar_migrate") as migrar:
                    with self.assertRaises(CommandError):
                        rodar(aplicar=True, backup_dir=tmp)
                entrada.assert_not_called()
                migrar.assert_not_called()

    def test_pos_checagem_ruim_e_erro_alto(self):
        with tempfile.TemporaryDirectory() as tmp:
            destino = self._mocks_felizes(tmp)
            with mock.patch.object(
                    ritual, "coletar_estado",
                    side_effect=[estado(), estado()]), \
                    mock.patch.object(
                        ritual, "criar_backup",
                        return_value=destino), \
                    mock.patch.object(
                        ritual, "conferir_backup",
                        return_value={"tamanho_bytes": 4,
                                      "sha256": "abc",
                                      "entradas": 10}), \
                    mock.patch(
                        "builtins.input",
                        return_value="APLICAR MIGRATIONS "
                                     "0014 0015 0016 0017 0018 0019 0020 0021 0022 0023 0024 0025"), \
                    mock.patch.object(ritual, "aplicar_migrate"):
                with self.assertRaises(CommandError) as ctx:
                    rodar(aplicar=True, backup_dir=tmp)
        self.assertIn("Pos-checagem nao fechou", str(ctx.exception))

    def test_migrate_usa_alias_erp(self):
        with mock.patch.object(ritual, "call_command") as chamar:
            ritual.aplicar_migrate()
        chamar.assert_called_once_with(
            "migrate", "aluno", database="erp", interactive=False)


class BackupTests(SimpleTestCase):
    def test_pasta_dentro_do_repo_recusada(self):
        from django.conf import settings
        dentro = str(Path(settings.BASE_DIR) / "backups")
        with self.assertRaises(CommandError):
            ritual.resolver_pasta_backup(dentro)
        with self.assertRaises(CommandError):
            ritual.resolver_pasta_backup(str(settings.BASE_DIR))

    def test_pasta_padrao_ao_lado_do_repo(self):
        from django.conf import settings
        pasta = ritual.resolver_pasta_backup()
        self.assertEqual(
            pasta,
            (Path(settings.BASE_DIR).resolve().parent
             / "backups-erpway"))

    @override_settings(DATABASES={
        "default": {"ENGINE": "django.db.backends.sqlite3"},
        "erp": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "postgres", "USER": "usuario.pooler",
            "PASSWORD": "segredo-que-nao-aparece",
            "HOST": "host.pooler", "PORT": 5432,
            "OPTIONS": {"sslmode": "require"},
        },
    })
    def test_pg_dump_senha_so_no_ambiente(self):
        capturado = {}

        def falso_run(comando, env=None, **kwargs):
            capturado["comando"] = comando
            capturado["env"] = env
            destino = Path(comando[comando.index("-f") + 1])
            destino.write_bytes(b"conteudo-do-dump")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(
                    ritual, "localizar_ferramenta",
                    return_value="pg_dump"), \
                mock.patch.object(
                    ritual.subprocess, "run",
                    side_effect=falso_run):
            destino = ritual.criar_backup(Path(tmp))
            self.assertTrue(destino.is_file())
        self.assertNotIn(
            "segredo-que-nao-aparece",
            " ".join(capturado["comando"]))
        self.assertEqual(
            capturado["env"]["PGPASSWORD"],
            "segredo-que-nao-aparece")
        self.assertEqual(capturado["env"]["PGSSLMODE"], "require")
        self.assertIn("-Fc", capturado["comando"])
        self.assertIn("--schema=public", capturado["comando"])

    @override_settings(DATABASES={
        "default": {"ENGINE": "django.db.backends.sqlite3"},
        "erp": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "postgres", "USER": "u", "PASSWORD": "p",
            "HOST": "h", "PORT": 5432, "OPTIONS": {},
        },
    })
    def test_pg_dump_falha_remove_parcial(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(
                    ritual, "localizar_ferramenta",
                    return_value="pg_dump"), \
                mock.patch.object(
                    ritual.subprocess, "run",
                    return_value=mock.Mock(
                        returncode=1, stdout="", stderr="erro")):
            with self.assertRaises(CommandError):
                ritual.criar_backup(Path(tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_conferir_backup_hash_e_lista(self):
        with tempfile.TemporaryDirectory() as tmp:
            arquivo = Path(tmp) / "b.dump"
            arquivo.write_bytes(b"abc123")
            lista = ("; comentario\n"
                     "1; 0 0 TABLE public django_migrations\n"
                     "2; 0 0 TABLE public auth_user\n")
            with mock.patch.object(
                    ritual, "localizar_ferramenta",
                    return_value="pg_restore"), \
                    mock.patch.object(
                        ritual.subprocess, "run",
                        return_value=mock.Mock(
                            returncode=0, stdout=lista,
                            stderr="")):
                info = ritual.conferir_backup(arquivo)
        self.assertEqual(info["tamanho_bytes"], 6)
        self.assertEqual(
            info["sha256"],
            hashlib.sha256(b"abc123").hexdigest())
        self.assertEqual(info["entradas"], 2)

    def test_conferir_backup_sem_tabela_chave_para(self):
        with tempfile.TemporaryDirectory() as tmp:
            arquivo = Path(tmp) / "b.dump"
            arquivo.write_bytes(b"abc")
            with mock.patch.object(
                    ritual, "localizar_ferramenta",
                    return_value="pg_restore"), \
                    mock.patch.object(
                        ritual.subprocess, "run",
                        return_value=mock.Mock(
                            returncode=0,
                            stdout="1; TABLE public outra\n",
                            stderr="")):
                with self.assertRaises(CommandError):
                    ritual.conferir_backup(arquivo)

    def test_ferramenta_por_variavel_de_ambiente(self):
        with tempfile.TemporaryDirectory() as tmp:
            ferramenta = Path(tmp) / "pg_dump.exe"
            ferramenta.write_bytes(b"x")
            with mock.patch.dict(
                    os.environ, {"ERP_PG_DUMP": str(ferramenta)}):
                self.assertEqual(
                    ritual.localizar_ferramenta(
                        "pg_dump", "ERP_PG_DUMP"),
                    str(ferramenta))
            with mock.patch.dict(
                    os.environ,
                    {"ERP_PG_DUMP": str(Path(tmp) / "nada.exe")}):
                with self.assertRaises(CommandError):
                    ritual.localizar_ferramenta(
                        "pg_dump", "ERP_PG_DUMP")
