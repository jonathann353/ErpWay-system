"""Prova dos gateways sem conta real: contrato + webhook assinado.

Cada adaptador e chamado com transporte falso e o pedido e
conferido campo a campo; cada webhook baixa so com a assinatura
do provedor e valor igual. Conta real/sandbox prova pelo botao
Testar conexao do Financeiro, com a chave so no painel.
"""

import base64
import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from aluno.dominios.core.servicos import ErroDominio
from aluno.dominios.pagamentos import adaptadores, gateway
from aluno.dominios.pagamentos import servicos_metodos
from aluno.models_plataforma import (
    Academia, CobrancaAluno, GatewayAcademia)

ALUNO = {"cod_aluno": 7, "nome_completo": "Ana Souza",
         "email": "ana@teste.com", "documento": "52998224725"}
DADOS = {"vencimento": "2027-01-10", "parcelas": 3,
         "endereco": {"street": "Rua A", "number": "10",
                      "locality": "Centro", "city": "Porto Alegre",
                      "region_code": "RS", "postal_code": "90000000",
                      "country": "BR"},
         "notification_url": "https://waygym.test/webhook/x/"}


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
        status = 200
        if isinstance(corpo, tuple):
            corpo, status = corpo
        return RespostaFake(corpo, status)


class ContratoAdaptadoresTests(TestCase):
    def test_asaas_recorrente_e_assinatura_mensal(self):
        transporte = TransporteFake(
            {"data": [{"id": "cus_1"}]},
            {"id": "sub_1"},
            {"data": [{"id": "pay_1",
                       "invoiceUrl": "https://fatura"}]})
        cliente = adaptadores.AsaasCliente("chave", "teste",
                                           transporte)
        resultado = cliente.cobrar(
            "cartao_recorrente", ALUNO, "149.90", "ref-1", DADOS)
        self.assertEqual(resultado["url"], "https://fatura")
        metodo, url, corpo, _ = transporte.chamadas[1]
        self.assertEqual((metodo, url.rsplit("/", 1)[-1]),
                         ("POST", "subscriptions"))
        self.assertEqual(corpo["cycle"], "MONTHLY")
        self.assertEqual(corpo["externalReference"], "ref-1")
        self.assertIn("api-sandbox.asaas.com", url)

    def test_asaas_testar_conexao(self):
        transporte = TransporteFake({"balance": 0})
        adaptadores.AsaasCliente("chave", "teste",
                                 transporte).testar()
        self.assertTrue(
            transporte.chamadas[0][1].endswith("/finance/balance"))

    def test_pagbank_boleto_e_checkout(self):
        transporte = TransporteFake(
            {"id": "ORDE_1", "charges": [{
                "status": "WAITING",
                "payment_method": {"boleto": {
                    "url": "https://boleto"}}}]})
        cliente = adaptadores.PagBankCliente("tok", "teste",
                                             transporte)
        resultado = cliente.cobrar(
            "boleto_hibrido", ALUNO, "149.90", "ref-1", DADOS)
        self.assertEqual(resultado["boleto_url"], "https://boleto")
        corpo = transporte.chamadas[0][2]
        self.assertEqual(
            corpo["charges"][0]["amount"]["value"], 14990)
        self.assertIn("sandbox.api.pagseguro.com",
                      transporte.chamadas[0][1])

    def test_pagarme_pix_e_link_com_referencia(self):
        transporte = TransporteFake(
            {"id": "or_1", "charges": [{"last_transaction": {
                "qr_code": "000201pix"}}]},
            {"id": "pl_1", "url": "https://link"})
        cliente = adaptadores.PagarMeCliente("sk", "teste",
                                             transporte)
        resultado = cliente.cobrar(
            "pix_manual", ALUNO, "149.90", "ref-1", DADOS)
        self.assertEqual(resultado["qr_code"], "000201pix")
        corpo = transporte.chamadas[0][2]
        self.assertEqual(corpo["code"], "ref-1")
        self.assertEqual(corpo["metadata"]["referencia"], "ref-1")
        cliente.cobrar("cartao_parcelado", ALUNO, "149.90",
                       "ref-2", DADOS)
        self.assertEqual(
            transporte.chamadas[1][2]["order_code"], "ref-2")

    @override_settings(STRIPE_PLATFORM_SECRET_KEY="sk_platform",
                       ERP_BASE_URL="https://waygym.test")
    def test_stripe_parcelado_e_testar(self):
        chamadas = []

        def transporte(url, data=None, headers=None, timeout=None):
            chamadas.append((url, data, headers))
            return RespostaFake({"id": "cs_1", "url": "https://pay"})

        cliente = adaptadores.StripeCliente(
            conta_conectada="acct_123", transporte=transporte)
        cliente.cobrar("cartao_parcelado", ALUNO, "149.90",
                       "ref-1", DADOS)
        corpo = chamadas[0][1]
        self.assertEqual(
            corpo["payment_method_options[card][installments]"
                  "[plan][count]"], 3)
        cliente.testar()
        self.assertTrue(chamadas[1][0].endswith("/v1/account"))
        self.assertEqual(chamadas[1][2]["Stripe-Account"],
                         "acct_123")


def _academia_com_gateway(nome_gateway, segredo="segredo-webhook"):
    academia = Academia.objects.create(
        nome=f"Academia {nome_gateway}",
        slug=f"academia-{nome_gateway}",
        email_responsavel="dono@teste.com",
        status=Academia.Status.ATIVA)
    from aluno.dominios.plataforma.dois_fatores import (
        cifrar_segredo)
    GatewayAcademia.objects.create(
        academia=academia, gateway=nome_gateway, ambiente="teste",
        access_token_cifrado=cifrar_segredo("token-academia"),
        webhook_secret_cifrado=cifrar_segredo(segredo),
        pix_manual=True, cartao_recorrente=True,
        boleto_hibrido=True, cartao_parcelado=True)
    cobranca = CobrancaAluno.objects.create(
        academia=academia, cod_aluno=7, metodo="pix_manual",
        valor=Decimal("149.90"),
        vencimento=timezone.localdate(),
        referencia_externa=f"ref-{nome_gateway}")
    return academia, cobranca


class WebhookAssinadoTests(TestCase):
    def test_asaas_baixa_so_com_token_e_valor(self):
        _academia, cobranca = _academia_com_gateway("asaas")
        corpo = {"event": "PAYMENT_RECEIVED", "payment": {
            "externalReference": "ref-asaas", "value": 149.90,
            "status": "RECEIVED"}}
        with self.assertRaises(ErroDominio):
            servicos_metodos.processar_webhook_gateway(
                "asaas", corpo, {"asaas-access-token": "errado"})
        servicos_metodos.processar_webhook_gateway(
            "asaas", corpo,
            {"asaas-access-token": "segredo-webhook"})
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "paga")

    def test_pagbank_assinatura_sha256_do_token(self):
        _academia, cobranca = _academia_com_gateway("pagbank")
        corpo = {"reference_id": "ref-pagbank", "charges": [{
            "status": "PAID", "amount": {"value": 14990}}]}
        bruto = json.dumps(corpo).encode()
        assinatura = hashlib.sha256(
            b"token-academia" + bruto).hexdigest()
        servicos_metodos.processar_webhook_gateway(
            "pagbank", corpo,
            {"x-authenticity-token": assinatura},
            corpo_bruto=bruto)
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "paga")

    def test_pagarme_basic_auth_e_data_code(self):
        _academia, cobranca = _academia_com_gateway("pagarme")
        corpo = {"type": "order.paid", "data": {
            "code": "ref-pagarme", "amount": 14990}}
        auth = "Basic " + base64.b64encode(
            b"waygym:segredo-webhook").decode()
        servicos_metodos.processar_webhook_gateway(
            "pagarme", corpo, {"authorization": auth})
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "paga")

    def test_stripe_sessao_sem_pagar_nao_baixa(self):
        _academia, cobranca = _academia_com_gateway(
            "stripe", segredo="whsec_teste")
        for status_pagamento, esperado in (
                ("unpaid", "pendente"), ("paid", "paga")):
            corpo = {"type": "checkout.session.completed",
                     "data": {"object": {
                         "client_reference_id": "ref-stripe",
                         "amount_total": 14990,
                         "payment_status": status_pagamento}}}
            bruto = json.dumps(corpo).encode()
            carimbo = str(int(time.time()))
            v1 = hmac.new(
                b"whsec_teste", carimbo.encode() + b"." + bruto,
                hashlib.sha256).hexdigest()
            servicos_metodos.processar_webhook_gateway(
                "stripe", corpo,
                {"stripe-signature": f"t={carimbo},v1={v1}"},
                corpo_bruto=bruto)
            cobranca.refresh_from_db()
            self.assertEqual(cobranca.status, esperado)

    def test_gateway_da_rota_diferente_recusa(self):
        _academia_com_gateway("asaas")
        corpo = {"reference_id": "ref-asaas", "charges": [{
            "status": "PAID", "amount": {"value": 14990}}]}
        with self.assertRaises(ErroDominio):
            servicos_metodos.processar_webhook_gateway(
                "pagbank", corpo,
                {"x-webhook-secret": "segredo-webhook"})

    def test_valor_divergente_nao_baixa(self):
        _academia, cobranca = _academia_com_gateway("asaas")
        corpo = {"event": "PAYMENT_RECEIVED", "payment": {
            "externalReference": "ref-asaas", "value": 1.00,
            "status": "RECEIVED"}}
        resultado = servicos_metodos.processar_webhook_gateway(
            "asaas", corpo,
            {"asaas-access-token": "segredo-webhook"})
        self.assertEqual(resultado.dados["status"], "divergent")
        cobranca.refresh_from_db()
        self.assertEqual(cobranca.status, "pendente")


class ContaDoGatewayTests(TestCase):
    def test_pix_outro_gateway_sem_conta_recusa(self):
        academia = Academia.objects.create(
            nome="Academia Sem Conta", slug="academia-sem-conta",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        GatewayAcademia.objects.create(
            academia=academia, gateway="asaas", pix_manual=True)
        with self.assertRaises(ErroDominio):
            gateway.exigir_metodo(academia.pk, "pix_manual")

    def test_testar_banco_direto_sem_rede(self):
        academia = Academia.objects.create(
            nome="Academia Direta", slug="academia-direta-teste",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        GatewayAcademia.objects.create(
            academia=academia, gateway="banco_direto",
            chave_pix="academia@teste.com",
            nome_recebedor="Academia Direta",
            cidade_recebedor="Porto Alegre", pix_manual=True)
        self.assertIn("válidos",
                      gateway.testar_conexao(academia.pk))

    def test_testar_asaas_com_transporte(self):
        academia, _cobranca = _academia_com_gateway("asaas")
        transporte = TransporteFake({"balance": 0})
        mensagem = gateway.testar_conexao(
            academia.pk, transporte=transporte)
        self.assertIn("Asaas (teste)", mensagem)
        self.assertIn("api-sandbox.asaas.com",
                      transporte.chamadas[0][1])
