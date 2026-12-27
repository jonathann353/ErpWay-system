"""Testes da cobrança SaaS (migration 0017).

Preços fechados: 149/249/449 e implantação 499/799/1199.
Webhook repetido não estende duas vezes; carência de 7 dias e
depois somente leitura; baixa manual auditada; isolamento entre
academias; dono fora da academia; pré-migration recusa honesta.
"""

import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from aluno.dominios.core import base
from aluno.dominios.plataforma import cobranca_saas, plataforma
from aluno.models_plataforma import (
    Academia, AssinaturaSaaS, AuditoriaPlataforma, CobrancaSaaS)

from .tests_b04 import TrialVencidoBase

DONO = override_settings(PLATFORM_OWNER_USERNAMES=("jonathan-dono",))


class CobrancaSaaSBase(TrialVencidoBase):
    def setUp(self):
        super().setUp()
        # Academia A ativa de novo: o foco aqui e a assinatura.
        self.academia_a.status = Academia.Status.ATIVA
        self.academia_a.trial_termina_em = None
        self.academia_a.save()
        User = get_user_model()
        self.dono = User.objects.create_user(
            "jonathan-dono", password="senha-dono-teste")
        cobranca_saas.salvar_assinatura(
            self.academia_a, {"plano_saas": "Profissional"}, self.dono)
        self.assinatura = AssinaturaSaaS.objects.get(
            academia=self.academia_a)


class PrecosEAssinaturaTests(CobrancaSaaSBase):
    def test_tabela_fechada(self):
        self.assertEqual(
            plataforma.precos_plano_saas("Essencial"),
            (Decimal("149.00"), Decimal("499.00")))
        self.assertEqual(
            plataforma.precos_plano_saas("Profissional"),
            (Decimal("249.00"), Decimal("799.00")))
        self.assertEqual(
            plataforma.precos_plano_saas("Premium"),
            (Decimal("449.00"), Decimal("1199.00")))
        self.assertEqual(self.assinatura.valor_mensal,
                         Decimal("249.00"))
        self.assertEqual(self.assinatura.valor_implantacao,
                         Decimal("799.00"))

    def test_valor_editavel_por_academia(self):
        cobranca_saas.salvar_assinatura(
            self.academia_a,
            {"plano_saas": "Profissional", "valor_mensal": "199,90"},
            self.dono)
        self.assinatura.refresh_from_db()
        self.assertEqual(self.assinatura.valor_mensal,
                         Decimal("199.90"))

    def test_formulario_nasce_com_valores_do_plano(self):
        # Sem assinatura salva: valores iniciais sao os da tabela
        # do plano atual da academia (Essencial na academia B).
        self.academia_b.plano_saas = "Essencial"
        self.academia_b.save(update_fields=["plano_saas"])
        resumo_b = cobranca_saas.resumo(self.academia_b)
        self.assertIsNone(resumo_b["assinatura"])
        self.assertEqual(resumo_b["valor_mensal_inicial"],
                         Decimal("149.00"))
        self.assertEqual(resumo_b["valor_implantacao_inicial"],
                         Decimal("499.00"))
        self.assertEqual(
            [(p["nome"], p["mensalidade"], p["implantacao"])
             for p in resumo_b["planos_precos"]],
            [("Essencial", "149.00", "499.00"),
             ("Profissional", "249.00", "799.00"),
             ("Premium", "449.00", "1199.00")])

    def test_assinatura_salva_nao_e_sobrescrita(self):
        # Desconto salvo continua sendo o valor inicial do
        # formulario, sem voltar para a tabela do plano.
        cobranca_saas.salvar_assinatura(
            self.academia_a,
            {"plano_saas": "Profissional",
             "valor_mensal": "199,90",
             "valor_implantacao": "399,90"},
            self.dono)
        resumo_a = cobranca_saas.resumo(self.academia_a)
        self.assertEqual(resumo_a["valor_mensal_inicial"],
                         Decimal("199.90"))
        self.assertEqual(resumo_a["valor_implantacao_inicial"],
                         Decimal("399.90"))

    def test_trocar_plano_preenche_valores_no_js(self):
        from pathlib import Path

        from django.conf import settings as dj_settings

        js = (Path(dj_settings.BASE_DIR) / "static" / "js"
              / "dono.js").read_text(encoding="utf-8")
        self.assertIn("data-form-assinatura-saas", js)
        self.assertIn('getAttribute("data-mensalidade")', js)
        self.assertIn('getAttribute("data-implantacao")', js)
        template = (Path(dj_settings.BASE_DIR) / "templates"
                    / "plataforma" / "dono.html").read_text(
                        encoding="utf-8")
        self.assertIn("data-form-assinatura-saas", template)
        self.assertIn('data-mensalidade="{{ plano.mensalidade }}"',
                      template)
        self.assertIn(
            'data-implantacao="{{ plano.implantacao }}"', template)

    def test_card_assinatura_sistema_resumo_real(self):
        cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono)
        resumo = cobranca_saas.resumo_plataforma()
        self.assertTrue(resumo["disponivel"])
        self.assertEqual(resumo["academias_com_assinatura"], 1)
        self.assertEqual(resumo["pendentes"], 1)
        self.assertEqual(resumo["valor_a_receber"],
                         Decimal("249.00"))
        self.assertEqual(resumo["pagas_no_mes"], 0)
        self.assertEqual(resumo["valor_recebido_no_mes"],
                         Decimal("0.00"))

    def test_card_sem_texto_de_fase_futura(self):
        from pathlib import Path

        from django.conf import settings as dj_settings

        template = (Path(dj_settings.BASE_DIR) / "templates"
                    / "plataforma" / "dono.html").read_text(
                        encoding="utf-8")
        self.assertNotIn("Próxima fase", template)
        self.assertNotIn("nada é cobrado por aqui", template)
        self.assertIn("assinatura_sistema", template)
        self.assertIn("valor_a_receber", template)

    def test_geracao_nao_duplica_pendente(self):
        um = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono)
        dois = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono)
        self.assertEqual(um.dados["cobranca"].pk,
                         dois.dados["cobranca"].pk)
        self.assertEqual(CobrancaSaaS.objects.count(), 1)
        cobranca = um.dados["cobranca"]
        self.assertTrue(cobranca.referencia_externa.startswith(
            "erpway-saas-v1-"))


class WebhookTests(CobrancaSaaSBase):
    def _webhook(self, cobranca, valor="249.00", status="approved"):
        resposta = {
            "status": status,
            "transaction_amount": float(valor),
            "external_reference": cobranca.referencia_externa,
        }
        return cobranca_saas.processar_webhook(resposta, "mp-saas-1")

    def test_aprovado_estende_e_repeticao_nao_estende_de_novo(self):
        cobranca = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono
        ).dados["cobranca"]
        self._webhook(cobranca)
        self.assinatura.refresh_from_db()
        fim = self.assinatura.periodo_termina_em
        self.assertEqual(fim, cobranca.periodo_fim)
        self._webhook(cobranca)
        self.assinatura.refresh_from_db()
        self.assertEqual(self.assinatura.periodo_termina_em, fim)
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "paga")

    def test_valor_divergente_nao_baixa(self):
        cobranca = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono
        ).dados["cobranca"]
        resultado = self._webhook(cobranca, valor="1.00")
        self.assertEqual(resultado.dados["status"], "divergent")
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "pendente")

    def test_referencia_de_aluno_nao_e_saas(self):
        resultado = cobranca_saas.processar_webhook(
            {"external_reference": "erpway-v1-1-2-202612-3-10000",
             "status": "approved", "transaction_amount": 100},
            "mp-aluno")
        self.assertIsNone(resultado)

    def test_webhook_http_com_assinatura_valida(self):
        cobranca = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono
        ).dados["cobranca"]
        segredo = "segredo-webhook-teste"
        import time as _time
        ts = str(int(_time.time()))
        manifest = f"id:mp-http;request-id:req-1;ts:{ts};"
        v1 = hmac.new(segredo.encode(), manifest.encode(),
                      hashlib.sha256).hexdigest()
        sdk = MagicMock()
        sdk.payment.return_value.get.return_value = {"response": {
            "status": "approved", "transaction_amount": 249.0,
            "external_reference": cobranca.referencia_externa}}
        with override_settings(MERCADO_PAGO_WEBHOOK_SECRET=segredo), \
                patch.object(base, "sdk", sdk):
            resposta = Client().post(
                reverse("webhook_mercadopago"),
                data=json.dumps({"data": {"id": "mp-http"}}),
                content_type="application/json",
                HTTP_X_SIGNATURE=f"ts={ts},v1={v1}",
                HTTP_X_REQUEST_ID="req-1")
        self.assertEqual(resposta.status_code, 200)
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "paga")


class CarenciaSomenteLeituraTests(CobrancaSaaSBase):
    def test_carencia_depois_somente_leitura(self):
        agora = timezone.now()
        self.assinatura.periodo_termina_em = agora - timedelta(days=3)
        self.assinatura.save()
        self.assertTrue(self.assinatura.em_carencia_em(agora))
        self.assertFalse(self.assinatura.somente_leitura_em(agora))
        self.assinatura.periodo_termina_em = agora - timedelta(days=8)
        self.assinatura.save()
        self.assertTrue(self.assinatura.somente_leitura_em(agora))
        academia = Academia.objects.get(pk=self.academia_a.pk)
        self.assertTrue(academia.somente_leitura)

    def test_admin_paga_mesmo_em_somente_leitura(self):
        self.assinatura.periodo_termina_em = (
            timezone.now() - timedelta(days=30))
        self.assinatura.save()
        cobranca = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono
        ).dados["cobranca"]
        sdk = MagicMock()
        sdk.payment.return_value.create.return_value = {"response": {
            "id": 12345, "status": "pending",
            "point_of_interaction": {"transaction_data": {
                "qr_code": "pix-copia-cola",
                "qr_code_base64": "aW1n"}}}}
        with patch.object(base, "sdk", sdk), \
                patch.object(base, "supabase", self.fake_tudo()):
            resposta = self.client.post(
                reverse("assinatura_pix", args=[cobranca.pk]),
                {"documento": "12345678000195",
                 "email": "admin@exemplo.com"})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()["qr_code"], "pix-copia-cola")


class BaixaManualEIsolamentoTests(CobrancaSaaSBase):
    def test_baixa_manual_com_auditoria_e_idempotente(self):
        cobranca = cobranca_saas.gerar_cobranca(
            self.academia_a, "implantacao", self.dono
        ).dados["cobranca"]
        cobranca_saas.baixa_manual(
            self.academia_a, cobranca.pk, self.dono,
            "Pix recebido fora do sistema")
        cobranca_saas.baixa_manual(
            self.academia_a, cobranca.pk, self.dono, "de novo")
        self.assinatura.refresh_from_db()
        self.assertIsNotNone(self.assinatura.implantacao_paga_em)
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="cobranca_saas_paga",
            academia=self.academia_a).exists())

    def test_admin_de_outra_academia_nao_paga(self):
        cobranca = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono
        ).dados["cobranca"]
        client_b = self.sessao(
            self.admin_b, "admin", self.academia_b)
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = client_b.post(
                reverse("assinatura_pix", args=[cobranca.pk]),
                {"documento": "12345678000195"})
        self.assertEqual(resposta.status_code, 404)

    @DONO
    def test_dono_gerencia_no_modal_e_nao_entra_na_academia(self):
        client = self.sessao(
            self.dono, "dono_plataforma", self.academia_a)
        with patch(
                "aluno.dominios.plataforma.academias._gate",
                return_value=(self.dono, None)):
            resposta = client.post(
                reverse("dono_academia_assinatura",
                        args=[self.academia_a.pk,
                              "gerar_mensalidade"]))
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(CobrancaSaaS.objects.filter(
            academia=self.academia_a).exists())
        resposta = client.get(reverse("dashboard"))
        self.assertEqual(resposta.status_code, 403)

    def test_pre_migration_recusa_honesta(self):
        with patch.object(cobranca_saas, "disponivel",
                          return_value=False):
            with self.assertRaises(Exception) as contexto:
                cobranca_saas.gerar_cobranca(
                    self.academia_a, "mensalidade", self.dono)
            self.assertIn("0017", contexto.exception.mensagem)
            self.assertIsNone(
                cobranca_saas.assinatura_da_academia(
                    self.academia_a.pk))
