from pathlib import Path

from django.test import SimpleTestCase

RAIZ = Path(__file__).resolve().parent.parent


class BlueprintProducaoTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.staging = (RAIZ / "render.yaml").read_text(encoding="utf-8")
        cls.producao = (RAIZ / "render.producao.yaml").read_text(
            encoding="utf-8")

    def test_staging_continua_gratuito_e_sem_producao(self):
        self.assertEqual(self.staging.count("plan: free"), 2)
        self.assertNotIn("plan: starter", self.staging)
        self.assertNotIn("waygym-producao", self.staging)

    def test_producao_paga_com_persistencia_e_healthcheck(self):
        self.assertEqual(self.producao.count("plan: starter"), 2)
        self.assertNotIn("plan: free", self.producao)
        self.assertIn('persistenceMode: "journal-snapshot"', self.producao)
        self.assertIn("healthCheckPath: /healthz/", self.producao)
        self.assertIn('autoDeployTrigger: "off"', self.producao)
        self.assertIn('value: "producao"', self.producao)
        self.assertIn("ipAllowList: []", self.producao)

    def test_producao_sem_valor_secreto_no_git(self):
        for nome in ("DJANGO_SECRET_KEY", "ERP_DB_PASSWORD",
                     "SUPABASE_SECRET_KEY", "MERCADO_PAGO_ACCESS_TOKEN",
                     "ERP_2FA_ENCRYPTION_KEY"):
            trecho = self.producao.split(f"key: {nome}", 1)[1][:60]
            self.assertIn("sync: false", trecho, nome)

    def test_runbook_de_ativacao_existe(self):
        runbook = (RAIZ / "docs/operacao/producao.md").read_text(
            encoding="utf-8")
        for marco in ("bootstrap_banco_vazio", "2FA", "Mercado Pago",
                      "Backup agendado", "Monitoramento", "waygym.com.br"):
            self.assertIn(marco, runbook)
