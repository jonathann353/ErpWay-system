"""Pacote 3 (H08/H09): CI, staging, boot fail-closed e seed demo."""

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

BASE_DIR = Path(settings.BASE_DIR)


class CiEBlueprintTest(SimpleTestCase):
    def test_ci_roda_suite_completa_sem_segredo(self):
        arquivo = BASE_DIR / ".github/workflows/ci.yml"
        if not arquivo.exists():
            # Connector sem permissao de workflow: copia versionada
            # para criacao manual (docs/operacao/staging.md).
            arquivo = BASE_DIR / "docs/operacao/ci-workflow.yml"
        ci = arquivo.read_text()
        self.assertIn("push:", ci)
        self.assertIn("pull_request:", ci)
        self.assertIn("cache: pip", ci)
        self.assertIn("pip-audit", ci)
        self.assertIn("makemigrations --check", ci)
        self.assertIn("scripts/rodar_testes_completos.py", ci)
        self.assertIn("contents: read", ci)
        self.assertNotIn("secrets.", ci)

    def test_script_descobre_todos_os_modulos(self):
        saida = subprocess.run(
            [sys.executable, "scripts/rodar_testes_completos.py",
             "--listar"],
            cwd=BASE_DIR, capture_output=True, text=True, timeout=60)
        self.assertEqual(saida.returncode, 0, saida.stderr)
        modulos = [linha for linha in saida.stdout.splitlines()
                   if linha.startswith("aluno.tests")]
        esperado = len(list((BASE_DIR / "aluno").glob("tests*.py")))
        self.assertEqual(len(modulos), esperado)
        self.assertIn("aluno.tests_pacote3_staging_ci", modulos)

    def test_blueprint_so_staging_gratuito_sem_cartao(self):
        blueprint = (BASE_DIR / "render.yaml").read_text()
        for trecho in (
                "name: erpway-staging",
                "name: erpway-staging-redis",
                "type: keyvalue",
                "plan: free",
                'value: "staging"',
                'autoDeployTrigger: "off"',
                "DJANGO_TRUST_PROXY_HEADERS",
                "ERP_BASE_URL", "healthCheckPath: /healthz/",
                "property: connectionString",
                "persistenceMode: \"off\""):
            self.assertIn(trecho, blueprint)
        # Producao fora do blueprint: nada pago pode fazer o Render
        # pedir cartao antes de o staging gratuito nascer.
        self.assertEqual(blueprint.count("plan: free"), 2)
        self.assertNotIn("plan: starter", blueprint)
        self.assertNotIn("name: erpway-system", blueprint)
        self.assertNotIn("name: erpway-redis\n", blueprint)
        self.assertNotIn('value: "producao"', blueprint)
        # preDeployCommand e recurso pago; migration do staging e
        # ritual manual antes do deploy (docs/operacao/staging.md).
        self.assertNotIn("preDeployCommand:", blueprint)
        self.assertNotIn("autoDeploy: false", blueprint)

    def test_static_url_absoluta(self):
        self.assertEqual(settings.STATIC_URL, "/static/")


class BootFailClosedTest(SimpleTestCase):
    def _importar_settings(self, env):
        ambiente = {
            "DJANGO_SECRET_KEY": "teste",
            "DJANGO_DEBUG": "False",
            "PATH": os.environ.get("PATH", ""),
        }
        ambiente.update(env)
        return subprocess.run(
            [sys.executable, "-c", "import erpway.settings"],
            cwd=BASE_DIR, env=ambiente, capture_output=True,
            text=True, timeout=60)

    def test_staging_sem_redis_e_base_url_recusa_boot(self):
        resultado = self._importar_settings(
            {"ERP_AMBIENTE": "staging"})
        self.assertNotEqual(resultado.returncode, 0)
        self.assertIn("REDIS_URL", resultado.stderr)
        self.assertIn("ERP_BASE_URL", resultado.stderr)

    def test_staging_completo_sobe(self):
        resultado = self._importar_settings({
            "ERP_AMBIENTE": "staging",
            "REDIS_URL": "redis://localhost:6379/0",
            "ERP_BASE_URL": "https://staging.exemplo.com",
        })
        self.assertEqual(resultado.returncode, 0, resultado.stderr)

    def test_desenvolvimento_sem_redis_continua_subindo(self):
        resultado = self._importar_settings({})
        self.assertEqual(resultado.returncode, 0, resultado.stderr)


class HealthzAmbienteTest(SimpleTestCase):
    def test_healthz_declara_ambiente_e_cache(self):
        dados = Client().get(reverse("healthz")).json()
        self.assertEqual(dados["ambiente"], "teste")
        self.assertIn("cache_compartilhado", dados)

    @override_settings(ERP_AMBIENTE="staging")
    def test_healthz_staging_sem_banco_e_503(self):
        resposta = Client().get(reverse("healthz"))
        self.assertEqual(resposta.status_code, 503)
        self.assertEqual(resposta.json()["banco"], "nao_configurado")


class SeedDemoTest(TestCase):
    def test_simulacao_nao_cria(self):
        from aluno.models_plataforma import Academia
        saida = StringIO()
        call_command("seed_demo_staging", stdout=saida)
        self.assertIn("Simulacao", saida.getvalue())
        self.assertFalse(Academia.objects.filter(
            slug="academia-demonstracao").exists())

    def test_aplicar_exige_frase_e_e_idempotente(self):
        from aluno.models_plataforma import Academia
        with self.assertRaises(CommandError):
            call_command("seed_demo_staging", aplicar=True)
        call_command(
            "seed_demo_staging", aplicar=True,
            confirmo="SEED DEMO STAGING", stdout=StringIO())
        saida = StringIO()
        call_command(
            "seed_demo_staging", aplicar=True,
            confirmo="SEED DEMO STAGING", stdout=saida)
        self.assertIn("ja existe", saida.getvalue())
        academia = Academia.objects.get(slug="academia-demonstracao")
        self.assertTrue(hasattr(academia, "configuracao"))

    @override_settings(ERP_AMBIENTE="producao")
    def test_recusa_em_producao(self):
        with self.assertRaises(CommandError):
            call_command(
                "seed_demo_staging", aplicar=True,
                confirmo="SEED DEMO STAGING", stdout=StringIO())
