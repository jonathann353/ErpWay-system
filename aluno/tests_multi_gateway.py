"""Multi-gateway + banco direto, provedores mockados."""

from unittest import mock

from django.test import TestCase, override_settings

from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.dominios.pagamentos import adaptadores, gateway
from aluno.dominios.pagamentos import servicos_metodos
from aluno.models_plataforma import Academia, GatewayAcademia


class RespostaFake:
    def __init__(self, corpo, status=200):
        self._corpo = corpo
        self.status_code = status

    def json(self):
        return self._corpo


class TransporteFake:
    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def __call__(self, metodo, url, json=None, headers=None,
                 timeout=None, data=None, auth=None):
        self.chamadas.append((metodo, url, json or data, headers))
        corpo = self.respostas.pop(0) if self.respostas else {}
        return RespostaFake(corpo)


ALUNO = {"cod_aluno": 7, "nome_completo": "Ana Souza",
         "email": "ana@teste.com", "documento": "52998224725"}


class BancoDiretoTests(TestCase):
    def test_br_code_com_crc_valido(self):
        payload = adaptadores.br_code_pix(
            "academia@teste.com", "Academia Way", "Porto Alegre",
            "149.90", "erpway-gateway-1")
        self.assertIn("br.gov.bcb.pix", payload)
        self.assertIn("149.90", payload)
        self.assertEqual(payload[-4:],
                         adaptadores._crc16(payload[:-4]))

    def test_pix_direto_registra_cobranca(self):
        academia = Academia.objects.create(
            nome="Academia Direta", slug="academia-direta",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        GatewayAcademia.objects.create(
            academia=academia, gateway="banco_direto",
            chave_pix="academia@teste.com",
            nome_recebedor="Academia Direta",
            cidade_recebedor="Porto Alegre", pix_manual=True)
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
        self.assertIn("br.gov.bcb.pix", resultado.dados["qr_code"])


class AdaptadoresTests(TestCase):
    def test_asaas_pix(self):
        transporte = TransporteFake(
            {"id": "cus_1"}, {"id": "pay_1", "invoiceUrl": "https://i"},
            {"payload": "000201pix", "encodedImage": "base64"})
        cliente = adaptadores.AsaasCliente("chave", "teste", transporte)
        resultado = cliente.cobrar(
            "pix_manual", ALUNO, "149.90", "ref-1",
            {"vencimento": "2027-01-10"})
        self.assertEqual(resultado["qr_code"], "000201pix")
        self.assertEqual(transporte.chamadas[1][2]["billingType"], "PIX")

    def test_pagbank_pix_e_recusa_recorrente(self):
        transporte = TransporteFake(
            {"id": "ORDE_1", "qr_codes": [{"text": "000201pix"}]})
        cliente = adaptadores.PagBankCliente("tok", "teste", transporte)
        resultado = cliente.cobrar(
            "pix_manual", ALUNO, "149.90", "ref-1", {})
        self.assertEqual(resultado["qr_code"], "000201pix")
        with self.assertRaises(ErroDominio):
            cliente.cobrar("cartao_recorrente", ALUNO, "149.90",
                           "ref-2", {})

    def test_pagarme_boleto(self):
        transporte = TransporteFake({"id": "or_1", "charges": [
            {"last_transaction": {"pdf": "https://boleto",
                                  "line": "123"}}]})
        cliente = adaptadores.PagarMeCliente("sk", "teste", transporte)
        resultado = cliente.cobrar(
            "boleto_hibrido", ALUNO, "149.90", "ref-1",
            {"vencimento": "2027-01-10"})
        self.assertEqual(resultado["boleto_url"], "https://boleto")

    @override_settings(STRIPE_PLATFORM_SECRET_KEY="sk_platform",
                       ERP_BASE_URL="https://waygym.test")
    def test_stripe_checkout_na_conta_conectada(self):
        chamadas = []

        def transporte(url, data=None, headers=None, timeout=None):
            chamadas.append((url, data, headers))
            return RespostaFake({"id": "cs_1", "url": "https://pay"})

        cliente = adaptadores.StripeCliente(
            conta_conectada="acct_123", transporte=transporte)
        resultado = cliente.cobrar(
            "cartao_recorrente", ALUNO, "149.90", "ref-1", {})
        self.assertEqual(resultado["url"], "https://pay")
        self.assertEqual(chamadas[0][2]["Stripe-Account"], "acct_123")
        self.assertEqual(chamadas[0][1]["mode"], "subscription")

    def test_matriz_suporte_honesta(self):
        self.assertNotIn("cartao_recorrente",
                         adaptadores.SUPORTE["pagbank"])
        self.assertNotIn("cartao_parcelado",
                         adaptadores.SUPORTE["banco_direto"])
        self.assertIn("pix_manual", adaptadores.SUPORTE["stripe"])
