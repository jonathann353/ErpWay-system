"""Salvar Financeiro: cada gateway/opcao sem erro 500.

Regressao 2026-12-27: clicar Salvar financeiro dava 500 em
qualquer opcao (inclusive so preencher a chave Pix).
"""

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore

from aluno.dominios.pagamentos.views_gateway import financeiro_gateway
from aluno.models_plataforma import Academia, GatewayAcademia


def _pedido(factory, academia, ator, dados):
    pedido = factory.post("/financeiro/", dados)
    pedido.session = SessionStore()
    pedido.session["papel"] = "admin"
    pedido.session["user_id"] = ator.pk
    pedido.session["academia_id"] = academia.pk
    pedido.academia_obj = academia
    pedido._messages = FallbackStorage(pedido)
    return pedido


BASE = {
    "ambiente": "teste", "public_key": "", "access_token": "",
    "webhook_secret": "", "pix_automatico_psp_url": "",
    "pix_automatico_chave": "", "pix_automatico_token": "",
    "chave_pix": "", "nome_recebedor": "", "cidade_recebedor": "",
    "pix_manual": "on",
}


class SalvarFinanceiroTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.academia = Academia.objects.create(
            nome="Academia Teste", slug="academia-teste-fin",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        self.ator = get_user_model().objects.create_user(
            username="adminfin", password="x")

    def _salvar(self, **extra):
        dados = dict(BASE, **extra)
        resposta = financeiro_gateway(
            _pedido(self.factory, self.academia, self.ator, dados))
        self.assertEqual(resposta.status_code, 302)
        return GatewayAcademia.objects.get(academia=self.academia)

    def test_so_chave_pix_banco_direto(self):
        config = self._salvar(
            gateway="banco_direto",
            chave_pix="academia@teste.com",
            cidade_recebedor="Porto Alegre")
        self.assertEqual(config.gateway, "banco_direto")
        self.assertEqual(config.chave_pix, "academia@teste.com")

    def test_cada_gateway(self):
        for gateway in ("mercadopago", "asaas", "pagbank",
                        "pagarme", "stripe", "banco_direto"):
            with self.subTest(gateway=gateway):
                extra = ({"chave_pix": "academia@teste.com",
                          "cidade_recebedor": "Porto Alegre"}
                         if gateway == "banco_direto" else {})
                config = self._salvar(gateway=gateway, **extra)
                self.assertEqual(config.gateway, gateway)

    def test_salvar_sem_mexer_em_nada(self):
        config = self._salvar(gateway="mercadopago")
        self.assertTrue(config.pix_manual)

    def test_todos_metodos_marcados(self):
        config = self._salvar(
            gateway="mercadopago", pix_automatico="on",
            cartao_recorrente="on", boleto_hibrido="on",
            cartao_parcelado="on", baixa_manual="on")
        self.assertTrue(config.cartao_recorrente)
        self.assertTrue(config.baixa_manual)


    def test_ambiente_decidido_pelo_servidor(self):
        # Campo Ambiente fora do admin: staging decide teste,
        # producao decide producao, mesmo com pedido forjado.
        from django.test import override_settings
        with override_settings(ERP_AMBIENTE="staging"):
            config = self._salvar(
                gateway="asaas", ambiente="producao")
            self.assertEqual(config.ambiente, "teste")
        with override_settings(ERP_AMBIENTE="producao"):
            config = self._salvar(
                gateway="asaas", ambiente="teste")
            self.assertEqual(config.ambiente, "producao")
            from aluno.dominios.pagamentos import gateway as gw
            resumo = gw.resumo_para_admin(self.academia.pk)
            self.assertEqual(resumo["ambiente"], "producao")

    def test_admin_sem_pix_automatico(self):
        # Pix Automatico nao e campo de gateway: interruptor
        # marcado nao liga o metodo pelo admin.
        config = self._salvar(
            gateway="asaas", pix_automatico="on")
        self.assertFalse(config.pix_automatico)
        from aluno.dominios.pagamentos import gateway as gw
        resumo = gw.resumo_para_admin(self.academia.pk)
        self.assertNotIn(
            "pix_automatico",
            [m["nome"] for m in resumo["metodos"]])

class ChavePixCelularTests(TestCase):
    def test_normaliza_celular_sem_duplicar_55(self):
        from aluno.dominios.pagamentos.adaptadores import (
            normalizar_chave_pix)
        for entrada in ("51999998888", "(51) 99999-8888",
                        "5551999998888", "+5551999998888",
                        "+55 51 99999-8888", "5133334444"):
            with self.subTest(entrada=entrada):
                esperado = ("+555133334444"
                            if entrada == "5133334444"
                            else "+5551999998888")
                self.assertEqual(
                    normalizar_chave_pix(entrada), esperado)

    def test_cpf_valido_continua_cpf(self):
        from aluno.dominios.pagamentos.adaptadores import (
            normalizar_chave_pix)
        self.assertEqual(
            normalizar_chave_pix("529.982.247-25"), "52998224725")
        self.assertEqual(
            normalizar_chave_pix("52998224725"), "52998224725")

    def test_salvar_banco_direto_celular_e_gerar_pix_aluno(self):
        from unittest import mock

        from aluno.dominios.core.servicos import ContextoOperacao
        from aluno.dominios.pagamentos import servicos_metodos
        academia = Academia.objects.create(
            nome="Academia Celular", slug="academia-celular",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        ator = get_user_model().objects.create_user(
            username="admincel", password="x")
        dados = dict(
            BASE, gateway="banco_direto",
            chave_pix="51999998888",
            nome_recebedor="Academia Celular",
            cidade_recebedor="Porto Alegre")
        resposta = financeiro_gateway(
            _pedido(RequestFactory(), academia, ator, dados))
        self.assertEqual(resposta.status_code, 302)
        config = GatewayAcademia.objects.get(academia=academia)
        self.assertEqual(config.chave_pix, "+5551999998888")
        contexto = ContextoOperacao(
            academia=academia, notificar=lambda *a, **k: 1)
        with mock.patch.object(
                servicos_metodos.base, "_linha",
                return_value={"nome": "Ana", "sobrenome": "Souza",
                              "email": "ana@teste.com",
                              "cpf": "52998224725"}), \
                mock.patch.object(
                    servicos_metodos, "plano_atual_do_aluno",
                    return_value={"Cod_plano": 1,
                                  "valor_mensalidade": "149.90"}):
            resultado = servicos_metodos.cobrar_via_gateway(
                contexto, 7, {"metodo": "pix_manual"})
        self.assertIn("+5551999998888",
                      resultado.dados["qr_code"])

    def test_template_popup_e_placeholder(self):
        from pathlib import Path

        from django.conf import settings
        texto = (Path(settings.BASE_DIR) / "templates"
                 / "financeiro_gateway.html").read_text()
        self.assertIn('{% include "feedback.html" %}', texto)
        self.assertIn("+55 51 99999-9999", texto)
        self.assertIn("CPF/CNPJ, e-mail ou chave aleatória", texto)
        self.assertIn("Testar conexão", texto)
        self.assertIn("flex flex-wrap", texto)
        self.assertIn("URL do webhook", texto)
        self.assertIn("data-copiar", texto)
        self.assertIn("resumo.urls_webhook", texto)

    def test_urls_webhook_por_gateway(self):
        from aluno.dominios.pagamentos import gateway as gateway_mod
        urls = {item["nome"]: item for item in
                gateway_mod.urls_webhook(
                    None, "https://staging.teste/")}
        self.assertEqual(
            urls["mercadopago"]["url"],
            "https://staging.teste/webhook/")
        self.assertTrue(urls["mercadopago"]["atual"])
        for nome in ("asaas", "pagbank", "pagarme", "stripe",
                     "banco_direto"):
            self.assertEqual(
                urls[nome]["url"],
                f"https://staging.teste/webhook/{nome}/")
        resumo = gateway_mod.resumo_para_admin(
            None, "https://staging.teste")
        self.assertEqual(
            resumo["urls_webhook"][0]["url"],
            "https://staging.teste/webhook/")
        from django.template.loader import render_to_string
        html = render_to_string("financeiro_gateway.html", {
            "resumo": resumo, "academia_nome": "Academia Teste",
            "inadimplencia": {"cobrancas": [], "assinaturas": []}})
        self.assertIn("https://staging.teste/webhook/", html)
        self.assertIn("https://staging.teste/webhook/asaas/", html)
        self.assertIn('data-copiar="webhook_mercadopago"', html)


class AtorAliasTests(TestCase):
    def test_ator_lido_do_alias_da_plataforma(self):
        from unittest import mock
        from aluno.dominios.pagamentos import views_gateway
        pedido = mock.Mock()
        pedido.session = {"user_id": 9}
        usuario = mock.Mock()
        usuario.objects.using.return_value.filter.return_value \
            .first.return_value = "ator"
        with mock.patch(
                "django.contrib.auth.get_user_model",
                return_value=usuario):
            self.assertEqual(views_gateway._ator(pedido), "ator")
        usuario.objects.using.assert_called_once()

