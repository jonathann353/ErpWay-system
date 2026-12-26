"""Pacote 8: CSP/SRI, CSV, tetos de importacao e KPI Decimal."""

import io
import re
import zipfile
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from aluno.dominios.academia import servicos
from aluno.dominios.academia.importacao import parse
from aluno.dominios.core.base import _foto_url
from aluno.dominios.plataforma.servicos import _celula_csv_segura

BASE = Path(settings.BASE_DIR)


class CspSriTest(TestCase):
    def test_csp_em_pagina_publica_e_erro(self):
        for caminho in ("/privacidade/", "/nao-existe-xyz/"):
            resposta = self.client.get(caminho)
            csp = resposta.headers.get("Content-Security-Policy", "")
            self.assertIn("default-src 'self'", csp)
            self.assertIn("object-src 'none'", csp)
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertNotIn("unpkg.com", csp)
            self.assertEqual(
                resposta.headers.get(
                    "Cross-Origin-Resource-Policy"), "same-origin")

    def test_toda_cdn_de_script_ou_estilo_tem_sri_e_versao(self):
        for template in (BASE / "templates").rglob("*.html"):
            texto = template.read_text()
            self.assertNotIn("3.x.x", texto, template)
            self.assertNotIn("code.highcharts.com/highcharts.js",
                             texto, template)
            for tag in re.findall(
                    r"<(?:script|link)[^>]+https://[^>]+>", texto):
                if "fonts.googleapis.com" in tag or \
                        "preconnect" in tag:
                    continue
                self.assertIn('integrity="sha384-', tag,
                              f"{template}: {tag}")
                self.assertIn('crossorigin="anonymous"', tag)

    def test_base_legado_sem_formulario_externo(self):
        texto = (BASE / "templates/base.html").read_text()
        self.assertNotIn("formsubmit", texto)
        self.assertNotIn("gmail.com", texto)


class CsvFotoTest(SimpleTestCase):
    def test_csv_dono_neutraliza_formula(self):
        for valor in ("=2+2", "+cmd", "-cmd", "@cmd", " =2+2"):
            self.assertTrue(
                _celula_csv_segura(valor).startswith("'"), valor)
        self.assertEqual(_celula_csv_segura("Academia"), "Academia")

    def test_foto_legada_so_https_ou_local(self):
        self.assertEqual(_foto_url({"foto": "http://x.test/a.jpg"}), "")
        self.assertEqual(_foto_url({"foto": "//x.test/a.jpg"}), "")
        self.assertEqual(
            _foto_url({"foto": "https://x.test/a.jpg"}),
            "https://x.test/a.jpg")
        self.assertEqual(_foto_url({"foto": "/media/a.jpg"}),
                         "/media/a.jpg")


class ImportacaoTetoTest(SimpleTestCase):
    def test_leitura_com_teto(self):
        arquivo = SimpleUploadedFile(
            "x.csv", b"a" * (parse.TAMANHO_MAXIMO + 10))
        with self.assertRaises(Exception):
            parse.ler_arquivo(arquivo)

    def test_xlsx_zip_bomb_recusado(self):
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, "w",
                             zipfile.ZIP_DEFLATED) as pacote:
            pacote.writestr("xl/worksheets/sheet1.xml",
                            "0" * (21 * 1024 * 1024))
        arquivo = SimpleUploadedFile("x.xlsx", saida.getvalue())
        with self.assertRaises(Exception):
            parse.ler_arquivo(arquivo)

    def test_csv_celula_gigante_recusada(self):
        conteudo = ("tipo;nome\ninstrutor;" + "a" * 3000).encode()
        arquivo = SimpleUploadedFile("x.csv", conteudo)
        with self.assertRaises(Exception):
            parse.ler_arquivo(arquivo)


class KpiDecimalTest(SimpleTestCase):
    def test_faturamento_decimal_e_ultimo_aprovado(self):
        pagamentos = [
            {"valor": "10.10", "status": "pending"},
            {"valor": "0.20", "status": "approved"},
            {"valor": "0.10", "status": "aprovado"},
            {"valor": "lixo", "status": "approved"},
        ]
        buscas = {
            "alunos": [], "instrutores": [],
            "pagamentos": pagamentos, "avaliacoes": [],
            "treinos_validade": [], "agenda": [], "planos": [],
        }
        with mock.patch.object(
                servicos.base, "_paralelo",
                return_value=buscas), \
                mock.patch.object(
                    servicos.base, "_linhas_supabase",
                    return_value={}), \
                mock.patch.object(
                    servicos.imagens, "aplicar_fotos"), \
                mock.patch(
                    "aluno.dominios.contas.convites."
                    "estados_primeiro_acesso", return_value={}):
            _erros, dados = servicos.dados_dashboard()
        self.assertEqual(dados["faturamento_aprovado"],
                         Decimal("0.30"))
        self.assertEqual(dados["faturamento_pendente"],
                         Decimal("10.10"))
        self.assertEqual(dados["ultimo_pagamento"],
                         Decimal("0.20"))
