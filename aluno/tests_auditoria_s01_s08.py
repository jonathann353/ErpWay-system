"""Auditoria 2026-12-27: correcoes S01-S08."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.template import engines
from django.test import RequestFactory, SimpleTestCase, override_settings

from aluno.dominios.academia import servicos
from aluno.dominios.contas import autenticacao
from aluno.dominios.core import lgpd
from aluno.dominios.plataforma import cobranca_saas

from .tests_cobranca_saas import CobrancaSaaSBase
from .tests_fase6 import Fase6Base


class S01XssTests(SimpleTestCase):
    def test_nome_com_aspas_nao_quebra_onclick(self):
        texto = Path(
            "templates/instrutor/dashboard.html").read_text()
        self.assertNotIn("'{{ aluno.nome }}'", texto)
        tpl = engines["django"].from_string(
            """<button onclick="f('{{ nome|escapejs }}')">x</button>""")
        html = tpl.render({"nome": "x');alert(1);//"})
        self.assertNotIn("x');alert", html)


class S02WebhookSaasTests(CobrancaSaaSBase):
    def _cobranca(self, mp="mp-esperado", status="pendente"):
        c = cobranca_saas.gerar_cobranca(
            self.academia_a, "mensalidade", self.dono
        ).dados["cobranca"]
        c.mp_payment_id = mp
        c.status = status
        c.save(update_fields=["mp_payment_id", "status"])
        return c

    def _hook(self, c, payment_id, status="approved"):
        return cobranca_saas.processar_webhook({
            "status": status, "transaction_amount": 249.0,
            "external_reference": c.referencia_externa}, payment_id)

    def test_pagamento_divergente_nao_cancela_nem_baixa(self):
        c = self._cobranca()
        r = self._hook(c, "mp-outro", status="cancelled")
        self.assertEqual(r.dados["status"], "divergent")
        c.refresh_from_db()
        self.assertEqual(c.status, "pendente")

    def test_aprovado_sobre_cancelada_baixa_e_estende(self):
        c = self._cobranca(status="cancelada")
        self._hook(c, "mp-esperado")
        c.refresh_from_db()
        self.assinatura.refresh_from_db()
        self.assertEqual(c.status, "paga")
        self.assertEqual(self.assinatura.periodo_termina_em,
                         c.periodo_fim)


class S03S05LgpdTests(Fase6Base):
    def test_exportacao_instrutor_sem_saude(self):
        instrutor = self.dados["a"]["instrutor"]
        dados = lgpd.exportar_titular(
            "instrutor", instrutor.cod_instrutor,
            self.academia_a.pk)
        for item in dados.get("avaliacoes_realizadas", []):
            for campo in ("peso", "altura", "imc", "meta",
                          "observacoes"):
                self.assertNotIn(campo, item)

    def test_registro_anonimizado_terminal(self):
        reg = SimpleNamespace(
            nome=lgpd.ROTULO_ANONIMO,
            email="anonimizado-aluno-1@removido.erpway.local")
        self.assertTrue(lgpd.registro_anonimizado(reg))


class S06ConversaoTests(SimpleTestCase):
    def test_telefone_sozinho_nao_vincula(self):
        alunos = [{"cod_aluno": 5, "email": "outro@exemplo.com",
                   "telefone": "(51) 99999-0000",
                   "documento": "123.456.789-00"}]
        with patch.object(servicos.leituras_orm, "alunos",
                          return_value=alunos):
            self.assertIsNone(servicos._aluno_existente(
                "", "51999990000", ""))

    def test_dedupe_falha_fechado(self):
        with patch.object(servicos.leituras_orm, "alunos",
                          side_effect=RuntimeError("x")):
            with self.assertRaises(Exception):
                servicos._aluno_existente("a@exemplo.com", "", "")


class S07ProxyTests(SimpleTestCase):
    def _req(self, xff=None):
        req = RequestFactory().get("/", REMOTE_ADDR="10.0.0.1")
        if xff:
            req.META["HTTP_X_FORWARDED_FOR"] = xff
        return req

    @override_settings(TRUST_PROXY_HEADERS=True,
                       PROXIES_CONFIAVEIS=1)
    def test_ip_cliente_atras_do_proxy(self):
        # Forjado a esquerda ignorado; cliente e o anterior ao
        # salto confiavel.
        self.assertEqual(
            autenticacao.ip_cliente(
                self._req("1.1.1.1, 203.0.113.9, 10.0.0.1")),
            "203.0.113.9")

    @override_settings(TRUST_PROXY_HEADERS=False)
    def test_sem_trust_ignora_xff(self):
        self.assertEqual(
            autenticacao.ip_cliente(self._req("203.0.113.9")),
            "10.0.0.1")


class S08PerfilTests(SimpleTestCase):
    def test_template_esconde_financeiro(self):
        texto = Path("templates/aluno/perfil.html").read_text()
        self.assertIn("mostrar_financeiro is not False", texto)
        views = Path(
            "aluno/dominios/academia/views_aluno.py").read_text()
        self.assertIn('"documento", "cpf"', views)
