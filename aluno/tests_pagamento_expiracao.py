"""Pagamento do aluno: Pix, cartao, boleto, contador, cancelar.

Regressoes do relato com todos os metodos habilitados: Pix da
pagina de metodos mandava corpo vazio e morria no CPF; campos
do cartao nao apareciam (CSP sem frame-src bloqueava os
iframes do Mercado Pago); boleto/Pix gerados nao tinham
cancelar nem contador; expirado cancela provedor+registro.
"""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from aluno.dominios.core.middleware import CSP_MODELO
from aluno.dominios.core.servicos import ContextoOperacao
from aluno.dominios.pagamentos import servicos, servicos_metodos
from aluno.models_plataforma import (
    Academia, CobrancaAluno, GatewayAcademia)
from aluno.tests_modalidades_pagamento import TransporteFake


class PagamentoExpiracaoBase(TestCase):
    def setUp(self):
        self.academia = Academia.objects.create(
            nome="Academia Teste", slug="academia-expiracao",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        from aluno.dominios.plataforma.dois_fatores import (
            cifrar_segredo)
        GatewayAcademia.objects.create(
            academia=self.academia,
            access_token_cifrado=cifrar_segredo("token-academia"),
            public_key="TEST-public",
            pix_manual=True, pix_automatico=True,
            cartao_recorrente=True, boleto_hibrido=True,
            cartao_parcelado=True, baixa_manual=True)
        self.contexto = ContextoOperacao(
            academia=self.academia, notificar=lambda *a, **k: 1)
        aluno = {"nome": "Ana", "sobrenome": "Souza",
                 "email": "ana@teste.com", "cpf": "52998224725",
                 "academia_id": self.academia.pk}
        plano = {"Cod_plano": 1, "valor_mensalidade": "149.90"}
        for alvo, retorno in (
                (servicos_metodos.base, aluno),
                (servicos.base, aluno)):
            patcher = mock.patch.object(
                alvo, "_linha", return_value=retorno)
            patcher.start()
            self.addCleanup(patcher.stop)
        for modulo in (servicos_metodos, servicos):
            patcher = mock.patch.object(
                modulo, "plano_atual_do_aluno",
                return_value=plano)
            patcher.start()
            self.addCleanup(patcher.stop)


class PixSemDocumentoNoCorpoTests(PagamentoExpiracaoBase):
    def test_gerar_pix_usa_cpf_do_cadastro_e_expira(self):
        # Pagina de metodos posta vazio: nome/e-mail/CPF vem do
        # cadastro, Pix nasce com date_of_expiration + expira_em.
        sdk = mock.Mock()
        sdk.payment.return_value.create.return_value = {
            "status": 201,
            "response": {
                "id": 999, "status": "pending",
                "point_of_interaction": {"transaction_data": {
                    "qr_code": "000201pix",
                    "qr_code_base64": "abc"}}}}
        with mock.patch.object(
                servicos, "_pagamentos_do_aluno",
                return_value=[]), \
                mock.patch.object(
                    servicos.escritas_orm,
                    "registrar_intencao_pix",
                    return_value=({}, True)), \
                mock.patch.object(
                    servicos.escritas_orm,
                    "concluir_intencao_pix", return_value=True), \
                mock.patch.object(
                    servicos.gateway_mod, "sdk_da_academia",
                    return_value=sdk):
            resultado = servicos.gerar_pix(
                self.contexto, 7, {})
        corpo = sdk.payment.return_value.create.call_args[0][0]
        self.assertEqual(
            corpo["payer"]["identification"],
            {"type": "CPF", "number": "52998224725"})
        self.assertIn("date_of_expiration", corpo)
        self.assertTrue(resultado.dados["expira_em"])
        self.assertEqual(resultado.dados["qr_code"], "000201pix")


class CartaoCspTests(TestCase):
    def test_csp_libera_iframes_do_mercado_pago(self):
        self.assertIn(
            "frame-src https://*.mercadopago.com", CSP_MODELO)


class CancelarEExpirarTests(PagamentoExpiracaoBase):
    def _cobranca(self, metodo="boleto_hibrido", **kw):
        return CobrancaAluno.objects.create(
            academia=self.academia, cod_aluno=7, metodo=metodo,
            valor=Decimal("149.90"),
            vencimento=timezone.localdate() + timedelta(days=3),
            status="pendente", provedor_id="222",
            provedor_id_secundario="333",
            referencia_externa=f"ref-{metodo}-{kw.get('sufixo', '')}",
            **{k: v for k, v in kw.items() if k != "sufixo"})

    def test_cancelar_boleto_cancela_boleto_e_pix_gemeo(self):
        cobranca = self._cobranca()
        transporte = TransporteFake(
            {"id": 222, "status": "cancelled"},
            {"id": 333, "status": "cancelled"})
        resultado = servicos_metodos.cancelar_cobranca(
            self.contexto, 7, cobranca.pk,
            transporte=transporte)
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "cancelada")
        self.assertEqual(resultado.dados["status"], "cancelada")
        urls = [chamada[1] for chamada in transporte.chamadas]
        self.assertTrue(any("/v1/payments/222" in u for u in urls))
        self.assertTrue(any("/v1/payments/333" in u for u in urls))
        # Idempotente: cancelar de novo nao chama o provedor.
        servicos_metodos.cancelar_cobranca(
            self.contexto, 7, cobranca.pk,
            transporte=transporte)
        self.assertEqual(len(transporte.chamadas), 2)

    def test_cancelar_de_outro_aluno_nao_existe(self):
        cobranca = self._cobranca()
        with self.assertRaises(Exception):
            servicos_metodos.cancelar_cobranca(
                self.contexto, 8, cobranca.pk,
                transporte=TransporteFake())
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "pendente")

    def test_pix_vencido_expira_no_historico(self):
        cobranca = self._cobranca(metodo="pix_manual")
        CobrancaAluno.objects.filter(pk=cobranca.pk).update(
            criado_em=timezone.now() - timedelta(minutes=31))
        transporte = TransporteFake(
            {"id": 222, "status": "cancelled"},
            {"id": 333, "status": "cancelled"})
        expiradas = servicos_metodos.expirar_cobrancas_vencidas(
            self.academia.pk, 7, transporte=transporte)
        cobranca.refresh_from_db()
        self.assertEqual(expiradas, 1)
        self.assertEqual(cobranca.status, "expirada")

    def test_boleto_dentro_do_prazo_nao_expira(self):
        cobranca = self._cobranca()
        expira = servicos_metodos.expira_em_cobranca(cobranca)
        self.assertGreater(expira, timezone.now())
        expiradas = servicos_metodos.expirar_cobrancas_vencidas(
            self.academia.pk, 7, transporte=TransporteFake())
        self.assertEqual(expiradas, 0)
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "pendente")

    def test_boleto_emitido_traz_expira_em_e_pix_gemeo_expira(self):
        transporte = TransporteFake(
            {"id": 222, "status": "pending",
             "external_resource_url": "https://mp/boleto",
             "transaction_details": {"barcode": "23790"}},
            {"id": 333, "status": "pending",
             "point_of_interaction": {"transaction_data": {
                 "qr_code": "000201pix",
                 "qr_code_base64": "abc"}}})
        resultado = servicos_metodos.emitir_boleto_hibrido(
            self.contexto, 7,
            {"cep": "90000000", "rua": "Rua A", "numero": "10",
             "bairro": "Centro", "cidade": "Porto Alegre",
             "uf": "RS"}, transporte=transporte)
        self.assertTrue(resultado.dados["expira_em"])
        corpo_pix = transporte.chamadas[1][2]
        self.assertIn("date_of_expiration", corpo_pix)


class PaginaMetodosRenderTests(PagamentoExpiracaoBase):
    def test_pagina_tem_cartao_contador_e_cancelar(self):
        from django.template.loader import render_to_string
        cobranca = CobrancaAluno.objects.create(
            academia=self.academia, cod_aluno=7,
            metodo="boleto_hibrido", valor=Decimal("149.90"),
            vencimento=timezone.localdate() + timedelta(days=3),
            status="pendente", referencia_externa="ref-render",
            boleto_url="https://mp/boleto")
        cobranca.expira_em_iso = (
            servicos_metodos.expira_em_cobranca(cobranca)
            .isoformat())
        metodos = {
            nome: {"ativo": True, "suportado": True}
            for nome in ("pix_manual", "cartao_recorrente",
                         "cartao_parcelado", "pix_automatico",
                         "boleto_hibrido")}
        html = render_to_string("pagamento_metodos.html", {
            "cod_aluno": 7, "valor_mensalidade": "149,90",
            "valor_numero": "149.90", "plano_nome": "Mensal",
            "cartao_salvo": None, "metodos": metodos,
            "public_key": "TEST-public", "gateway": "mercadopago",
            "assinaturas": [], "cobrancas": [cobranca],
            "aguarda_0020": False, "csp_nonce": "nonce-teste"})
        self.assertIn("Carregando campos do cartão", html)
        self.assertIn("data-contador", html)
        self.assertIn("data-cancelar-cobranca", html)
        self.assertIn("mostrarResultado", html)
        self.assertIn("expira em", html)
