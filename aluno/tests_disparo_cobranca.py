"""Proxima cobranca e disparo manual do admin (2026-12-30).

Jonathan ajustou o vencimento para dia 31 com o cartao ja
autorizado cobrando dia 30: a tela mostrava vencimento 31 e
proxima cobranca 30 sem explicar, e a proxima nunca avancava
apos o ciclo. E pediu botao no admin para disparar a
cobranca automatica sem esperar a rotina diaria.
"""

from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase
from django.utils import timezone

from aluno.dominios.pagamentos import servicos_metodos
from aluno.dominios.pagamentos.views_gateway import financeiro_gateway
from aluno.models_plataforma import (
    Academia, AssinaturaAluno, CobrancaAluno, GatewayAcademia)
from aluno.tests_modalidades_pagamento import TransporteFake


class DisparoBase(TestCase):
    def setUp(self):
        self.academia = Academia.objects.create(
            nome="Academia Teste", slug="academia-disparo",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        from aluno.dominios.plataforma.dois_fatores import (
            cifrar_segredo)
        GatewayAcademia.objects.create(
            academia=self.academia,
            access_token_cifrado=cifrar_segredo("APP_USR-token"),
            public_key="APP_USR-public",
            pix_automatico=True, cartao_recorrente=True,
            pix_automatico_psp_url="https://psp.teste",
            pix_automatico_chave="academia@teste.com",
            pix_automatico_token_cifrado=cifrar_segredo("token-psp"))
        aluno = {"nome": "Ana", "sobrenome": "Souza",
                 "email": "ana@teste.com", "cpf": "52998224725"}
        plano = {"Cod_plano": 1, "valor_mensalidade": "149.90"}
        for alvo, retorno in (("_linha", aluno),):
            patcher = mock.patch.object(
                servicos_metodos.base, alvo, return_value=retorno)
            patcher.start(); self.addCleanup(patcher.stop)
        patcher = mock.patch.object(
            servicos_metodos, "plano_atual_do_aluno",
            return_value=plano)
        patcher.start(); self.addCleanup(patcher.stop)

    def _cartao(self, dia=30, proxima=date(2026, 12, 30)):
        return AssinaturaAluno.objects.create(
            academia=self.academia, cod_aluno=7,
            metodo="cartao_recorrente", status="ativa",
            valor=Decimal("149.90"), dia_vencimento=dia,
            provedor_id="pre-1", referencia_externa="ref-cartao",
            cartao_bandeira="master", cartao_final="3311",
            proxima_cobranca=proxima)


class ProximaCobrancaTests(DisparoBase):
    def test_editar_dia_nao_finge_mudar_cartao_autorizado(self):
        assinatura = self._cartao(dia=30)
        servicos_metodos.atualizar_dia_assinaturas(
            self.academia.pk, 7, 31)
        assinatura.refresh_from_db()
        # Data real do provedor fica; dia novo vale ao reativar.
        self.assertEqual(assinatura.dia_vencimento, 30)
        self.assertEqual(assinatura.proxima_cobranca,
                         date(2026, 12, 30))

    def test_ciclo_pago_avanca_proxima_uma_vez(self):
        assinatura = self._cartao(dia=31)
        cob = {"payment_id": "pay-1", "status": "processed",
               "payment": {"status": "approved"}}
        self.assertTrue(
            servicos_metodos._espelhar_ciclo(assinatura, cob))
        assinatura.refresh_from_db()
        # Ancora no dia real do ciclo (30), nao no dia editado.
        self.assertEqual(assinatura.dia_vencimento, 30)
        self.assertEqual(assinatura.proxima_cobranca,
                         date(2027, 1, 30))
        cobranca = CobrancaAluno.objects.get(
            referencia_externa=f"erpway-ciclo-{assinatura.pk}-pay-1")
        self.assertEqual(
            (cobranca.status, cobranca.vencimento),
            ("paga", date(2026, 12, 30)))
        # Repetir a sincronizacao nao avanca nem muda o ciclo.
        self.assertFalse(
            servicos_metodos._espelhar_ciclo(assinatura, cob))
        assinatura.refresh_from_db()
        cobranca.refresh_from_db()
        self.assertEqual(assinatura.proxima_cobranca,
                         date(2027, 1, 30))
        self.assertEqual(cobranca.vencimento, date(2026, 12, 30))

    def test_ciclo_recusado_marca_e_nao_reconta(self):
        assinatura = self._cartao()
        cob = {"payment_id": "pay-2", "status": "processed",
               "payment": {"status": "rejected"}}
        servicos_metodos._espelhar_ciclo(assinatura, cob)
        servicos_metodos._espelhar_ciclo(assinatura, cob)
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "inadimplente")
        self.assertEqual(assinatura.tentativas_falha, 1)
        self.assertEqual(assinatura.proxima_cobranca,
                         date(2027, 1, 30))

    def test_ciclo_agendado_nao_avanca(self):
        assinatura = self._cartao()
        servicos_metodos._espelhar_ciclo(
            assinatura,
            {"payment_id": "pay-3", "status": "scheduled",
             "payment": {}})
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.proxima_cobranca,
                         date(2026, 12, 30))

    def test_mes_curto_mantem_ancora_31(self):
        assinatura = self._cartao(dia=31,
                                  proxima=date(2027, 2, 28))
        servicos_metodos._espelhar_ciclo(
            assinatura,
            {"payment_id": "pay-4", "status": "processed",
             "payment": {"status": "approved"}})
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.dia_vencimento, 31)
        self.assertEqual(assinatura.proxima_cobranca,
                         date(2027, 3, 31))


class DisparoAdminTests(DisparoBase):
    def test_disparo_sincroniza_cartao_e_baixa(self):
        assinatura = self._cartao(
            proxima=timezone.localdate())
        transporte = TransporteFake(
            {"id": "pre-1", "status": "authorized"},
            {"results": [
                {"payment_id": "pay-9", "status": "processed",
                 "payment": {"status": "approved"}}]})
        resultado = servicos_metodos. \
            disparar_cobrancas_automaticas(
                self.academia.pk, transporte=transporte)
        self.assertEqual(resultado["erros"], [])
        self.assertEqual(resultado["pix_enviadas"], 0)
        self.assertGreaterEqual(
            resultado["assinaturas_atualizadas"], 1)
        assinatura.refresh_from_db()
        self.assertGreater(assinatura.proxima_cobranca,
                           timezone.localdate())
        self.assertTrue(CobrancaAluno.objects.filter(
            metodo="cartao_recorrente", status="paga").exists())

    def test_disparo_envia_pix_automatico_na_janela(self):
        AssinaturaAluno.objects.create(
            academia=self.academia, cod_aluno=7,
            metodo="pix_automatico", status="ativa",
            valor=Decimal("149.90"), dia_vencimento=5,
            provedor_id="rec-1", referencia_externa="ref-pix",
            proxima_cobranca=timezone.localdate()
            + timedelta(days=3))
        transporte = TransporteFake(
            {"status": "ATIVA"}, {"idRec": "rec-1",
                                  "status": "APROVADA"})
        resultado = servicos_metodos. \
            disparar_cobrancas_automaticas(
                self.academia.pk, transporte=transporte)
        self.assertEqual(resultado["pix_enviadas"], 1)
        self.assertTrue(CobrancaAluno.objects.filter(
            metodo="pix_automatico", status="pendente").exists())

    def test_botao_no_financeiro_so_admin_dispara(self):
        ator = get_user_model().objects.create_user(
            username="admindisparo", password="x")
        pedido = RequestFactory().post(
            "/financeiro/", {"acao": "disparar_cobrancas"})
        pedido.session = SessionStore()
        pedido.session["papel"] = "admin"
        pedido.session["user_id"] = ator.pk
        pedido.session["academia_id"] = self.academia.pk
        pedido.academia_obj = self.academia
        pedido._messages = FallbackStorage(pedido)
        with mock.patch.object(
                servicos_metodos,
                "disparar_cobrancas_automaticas",
                return_value={"pix_enviadas": 1,
                              "assinaturas_atualizadas": 2,
                              "erros": []}) as disparar:
            resposta = financeiro_gateway(pedido)
        self.assertEqual(resposta.status_code, 302)
        disparar.assert_called_once_with(self.academia.pk)
        mensagens = [str(m) for m in pedido._messages]
        self.assertTrue(any("disparada" in m for m in mensagens))

    def test_template_tem_botao_e_lista(self):
        from pathlib import Path

        from django.conf import settings
        from django.template.loader import render_to_string

        from aluno.dominios.pagamentos import gateway as gateway_mod
        texto = (Path(settings.BASE_DIR) / "templates"
                 / "financeiro_gateway.html").read_text()
        self.assertIn("Disparar cobrança automática agora", texto)
        self.assertIn('value="disparar_cobrancas"', texto)
        self.assertIn("data-confirmar-disparo", texto)
        assinatura = self._cartao()
        html = render_to_string("financeiro_gateway.html", {
            "resumo": gateway_mod.resumo_para_admin(
                self.academia.pk, "https://staging.teste"),
            "academia_nome": "Academia Teste",
            "inadimplencia": {"cobrancas": [], "assinaturas": []},
            "assinaturas_automaticas": [assinatura]})
        self.assertIn("próxima cobrança 30/12/2026", html)
        self.assertIn("Disparar cobrança automática agora", html)
