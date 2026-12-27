"""Backup standalone e ensaio de restore: travas com mocks."""

import os
import tempfile
import time
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from aluno.management.commands import _backup_restore as lib
from aluno.management.commands import backup_banco as backup
from aluno.management.commands import ensaio_restore as ensaio

ORIGEM = {
    "ENGINE": "django.db.backends.postgresql",
    "HOST": "aws-0-sa-east-1.pooler.supabase.com",
    "PORT": 5432, "NAME": "postgres",
    "USER": "postgres.origemref123",
    "PASSWORD": "segredo-origem",
    "OPTIONS": {"sslmode": "require"},
}
DESTINO_ENV = {
    "ERP_RESTORE_DB_HOST": "aws-0-sa-east-1.pooler.supabase.com",
    "ERP_RESTORE_DB_NAME": "postgres",
    "ERP_RESTORE_DB_USER": "postgres.destinoref456",
    "ERP_RESTORE_DB_PASSWORD": "segredo-destino",
    "ERP_RESTORE_AMBIENTE": "ensaio",
}
CONFERENCIA = {
    "tamanho_bytes": 1234, "sha256": "a" * 64, "entradas": 99,
}


def bancos():
    return {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        },
        "erp": dict(ORIGEM),
    }


class BackupBancoTests(SimpleTestCase):
    def test_simulacao_mascara_origem_e_nao_grava(self):
        with tempfile.TemporaryDirectory() as tmp, \
                override_settings(DATABASES=bancos()), \
                mock.patch.object(backup, "criar_backup") as criar:
            saida = StringIO()
            call_command(
                "backup_banco", backup_dir=tmp, stdout=saida)
        criar.assert_not_called()
        texto = saida.getvalue()
        self.assertIn("SIMULACAO", texto)
        self.assertIn("***.pooler.supabase.com", texto)
        self.assertIn("backup-erp-", texto)
        self.assertNotIn("segredo-origem", texto)
        self.assertNotIn("origemref123", texto)

    def test_aplicar_confere_e_retencao_mantem_recentes(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            agora = time.time()
            for indice in range(6):
                arquivo = pasta / f"backup-erp-antigo{indice}.dump"
                arquivo.write_bytes(b"x")
                velho = agora - (60 + indice) * 24 * 3600
                os.utime(arquivo, (velho, velho))
            novo = pasta / "backup-erp-novo.dump"
            novo.write_bytes(b"dump")
            with override_settings(DATABASES=bancos()), \
                    mock.patch.object(
                        backup, "pasta_padrao",
                        return_value=pasta.resolve()), \
                    mock.patch.object(
                        backup, "criar_backup",
                        return_value=novo), \
                    mock.patch.object(
                        backup, "conferir_backup",
                        return_value=CONFERENCIA):
                saida = StringIO()
                call_command(
                    "backup_banco", aplicar=True,
                    backup_dir=tmp, retencao_semanas=8,
                    stdout=saida)
            restantes = sorted(
                caminho.name for caminho in pasta.glob("*.dump"))
        # 4 mais recentes ficam (novo + 3 antigos), 3 velhos saem.
        self.assertEqual(len(restantes), 4)
        self.assertIn("backup-erp-novo.dump", restantes)
        self.assertIn("sha256: " + "a" * 64, saida.getvalue())
        self.assertNotIn("segredo", saida.getvalue())

    def test_retencao_fora_da_pasta_padrao_recusa(self):
        with tempfile.TemporaryDirectory() as tmp, \
                override_settings(DATABASES=bancos()):
            with self.assertRaises(CommandError):
                call_command(
                    "backup_banco", backup_dir=tmp,
                    retencao_semanas=8, stdout=StringIO())


class EnsaioRestoreTests(SimpleTestCase):
    def _arquivo(self, tmp):
        caminho = Path(tmp) / "backup-erp-teste.dump"
        caminho.write_bytes(b"dump")
        return caminho

    def _rodar(self, caminho, aplicar=False, entrada=None):
        saida = StringIO()
        with override_settings(DATABASES=bancos()), \
                mock.patch.dict(os.environ, DESTINO_ENV), \
                mock.patch.object(
                    ensaio, "conferir_backup",
                    return_value=CONFERENCIA), \
                mock.patch.object(
                    ensaio, "exigir_destino_vazio",
                    return_value=[]) as vazio, \
                mock.patch.object(ensaio, "restaurar") as restaurar, \
                mock.patch.object(
                    ensaio, "pos_checar",
                    return_value={
                        "cenario": "ja_aplicadas",
                        "registros": 34, "pendentes": [],
                        "plataforma_presentes": 15,
                        "plataforma_total": 15,
                        "contagens": {
                            tabela: 1
                            for tabela in ensaio.TABELAS_CONTAGEM},
                    }), \
                mock.patch(
                    "builtins.input", return_value=entrada):
            call_command(
                "ensaio_restore", str(caminho), aplicar=aplicar,
                stdout=saida)
        return saida.getvalue(), vazio, restaurar

    def test_simulacao_prova_vazio_e_nao_restaura(self):
        with tempfile.TemporaryDirectory() as tmp:
            texto, vazio, restaurar = self._rodar(
                self._arquivo(tmp))
        vazio.assert_called_once()
        restaurar.assert_not_called()
        self.assertIn("SIMULACAO", texto)
        self.assertIn("RPO", texto)
        self.assertIn(ensaio.FRASE_CONFIRMACAO, texto)
        self.assertNotIn("segredo", texto)
        self.assertNotIn("destinoref456", texto)

    def test_frase_errada_nao_restaura(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = self._arquivo(tmp)
            with self.assertRaises(CommandError):
                self._rodar(caminho, aplicar=True,
                            entrada="restaurar")
        # restaurar e conferido no teste seguinte; aqui a
        # excecao prova que parou antes da pos-checagem.

    def test_aplicar_restaura_e_pos_checa(self):
        with tempfile.TemporaryDirectory() as tmp:
            texto, vazio, restaurar = self._rodar(
                self._arquivo(tmp), aplicar=True,
                entrada=ensaio.FRASE_CONFIRMACAO)
        self.assertEqual(vazio.call_count, 2)
        restaurar.assert_called_once()
        self.assertIn("ja_aplicadas", texto)
        self.assertIn("RTO", texto)
        self.assertIn("contagem plataforma_academia: 1", texto)

    def test_mesmo_projeto_supabase_recusa(self):
        destino = dict(ORIGEM)
        destino["HOST"] = "db.origemref123.supabase.co"
        destino["USER"] = "postgres"
        self.assertTrue(lib.mesma_origem_destino(ORIGEM, destino))
        with tempfile.TemporaryDirectory() as tmp:
            caminho = self._arquivo(tmp)
            ambiente = dict(DESTINO_ENV)
            ambiente["ERP_RESTORE_DB_USER"] = (
                "postgres.origemref123")
            with override_settings(DATABASES=bancos()), \
                    mock.patch.dict(os.environ, ambiente), \
                    mock.patch.object(
                        ensaio, "restaurar") as restaurar:
                with self.assertRaises(CommandError):
                    call_command(
                        "ensaio_restore", str(caminho),
                        aplicar=True, stdout=StringIO())
            restaurar.assert_not_called()

    def test_destino_nao_vazio_recusa(self):
        cursor = mock.MagicMock()
        cursor.fetchall.side_effect = [
            [("aluno",)], []]
        conexao = mock.MagicMock()
        conexao.cursor.return_value.__enter__.return_value = cursor
        with mock.patch.object(
                ensaio, "conectar_destino",
                return_value=conexao):
            with self.assertRaises(CommandError) as ctx:
                ensaio.exigir_destino_vazio({"HOST": "x"})
        self.assertIn("nao esta vazio", str(ctx.exception))

    def test_restaurar_preserva_schema_public_existente(self):
        listagem = mock.Mock(
            returncode=0,
            stdout=(
                "4; 2615 2200 SCHEMA - public pg_database_owner\n"
                "3121; 0 0 COMMENT - SCHEMA public dono\n"
                "220; 1259 16412 TABLE public aluno postgres\n"))
        restaurado = mock.Mock(returncode=0, stdout="", stderr="")
        config = {
            "HOST": "destino", "PORT": 5432, "NAME": "postgres",
            "USER": "postgres.ref", "PASSWORD": "segredo",
            "OPTIONS": {"sslmode": "require"},
        }
        with mock.patch.object(
                ensaio, "localizar_ferramenta",
                return_value="pg_restore"), \
                mock.patch.object(
                    ensaio.subprocess, "run",
                    side_effect=[listagem, restaurado]) as rodar:
            ensaio.restaurar(Path("backup.dump"), config)
        comando = rodar.call_args_list[1].args[0]
        self.assertIn("--single-transaction", comando)
        self.assertNotIn("--clean", comando)
        self.assertIn("-L", comando)
        ambiente = rodar.call_args_list[1].kwargs["env"]
        self.assertEqual(ambiente["PGPASSWORD"], "segredo")
        self.assertNotIn("segredo", " ".join(comando))

    def test_producao_e_variaveis_faltando_recusam(self):
        ambiente = dict(DESTINO_ENV)
        ambiente["ERP_RESTORE_AMBIENTE"] = "producao"
        with self.assertRaises(CommandError):
            lib.config_destino_restore(ambiente)
        with self.assertRaises(CommandError) as ctx:
            lib.config_destino_restore({})
        self.assertIn("ERP_RESTORE_DB_HOST", str(ctx.exception))
        self.assertNotIn("segredo", str(ctx.exception))
