"""Multi-gateway + banco direto, provedores mockados."""

from unittest import mock

from django.test import TestCase, override_settings

from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.dominios.pagamentos import adaptadores, gateway, servicos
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


def _emv(payload):
    campos, i = {}, 0
    while i < len(payload):
        campo, tamanho = payload[i:i+2], int(payload[i+2:i+4])
        campos[campo] = payload[i+4:i+4+tamanho]
        i += 4 + tamanho
    assert i == len(payload)
    return campos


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
        campos = _emv(resultado.dados["qr_code"])
        conta = _emv(campos["26"])
        self.assertEqual(conta["00"], "br.gov.bcb.pix")
        self.assertEqual(conta["01"], "academia@teste.com")
        self.assertEqual(campos["54"], "149.90")
        self.assertEqual(campos["59"], "Academia Direta")
        self.assertEqual(campos["60"], "Porto Alegre")
        txid = _emv(campos["62"])["05"]
        self.assertRegex(txid, r"^WG[0-9A-F]{23}$")
        self.assertEqual(
            resultado.dados["qr_code"][-4:],
            adaptadores._crc16(resultado.dados["qr_code"][:-4]))
        # QR imagem do mesmo payload copia-e-cola.
        import base64
        png = base64.b64decode(resultado.dados["qr_code_base64"])
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertEqual(
            resultado.dados["qr_code_base64"],
            adaptadores.qr_png_base64(resultado.dados["qr_code"]))

    def test_br_code_sem_cidade_recusa_sem_inventar(self):
        with self.assertRaises(ErroDominio):
            adaptadores.br_code_pix(
                "academia@teste.com", "Academia", "", "10.00", "WG1")

    def test_chave_invalida_recusa(self):
        with self.assertRaises(ErroDominio):
            adaptadores.br_code_pix(
                "nao-e-chave", "Academia", "Cidade", "10.00", "WG1")


class AdaptadoresTests(TestCase):
    def test_asaas_pix(self):
        transporte = TransporteFake(
            {"data": []}, {"id": "cus_1"},
            {"id": "pay_1", "invoiceUrl": "https://i"},
            {"payload": "000201pix", "encodedImage": "base64"})
        cliente = adaptadores.AsaasCliente("chave", "teste", transporte)
        resultado = cliente.cobrar(
            "pix_manual", ALUNO, "149.90", "ref-1",
            {"vencimento": "2027-01-10"})
        self.assertEqual(resultado["qr_code"], "000201pix")
        self.assertEqual(transporte.chamadas[2][2]["billingType"], "PIX")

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


class BotaoPixAlunoBancoDiretoTests(TestCase):
    def test_botao_principal_nao_cai_no_mercado_pago(self):
        academia = Academia.objects.create(
            nome="Academia Direta", slug="academia-botao-pix",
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
                servicos, "plano_atual_do_aluno",
                return_value={"Cod_plano": 1,
                              "valor_mensalidade": "149.90"}), \
                mock.patch.object(
                    servicos.base, "_linha",
                    return_value={"nome": "Ana", "email": "ana@teste.com",
                                  "academia_id": academia.pk}), \
                mock.patch.object(
                    servicos_metodos, "plano_atual_do_aluno",
                    return_value={"Cod_plano": 1,
                                  "valor_mensalidade": "149.90"}), \
                mock.patch.object(
                    servicos_metodos.base, "_linha",
                    return_value={"nome": "Ana", "sobrenome": "Souza",
                                  "email": "ana@teste.com",
                                  "cpf": "52998224725"}):
            resultado = servicos.gerar_pix(contexto, 7, {})
        campos = _emv(resultado.dados["qr_code"])
        self.assertEqual(_emv(campos["26"])["01"],
                         "academia@teste.com")
        self.assertNotIn("mpqrinter", resultado.dados["qr_code"])
        self.assertTrue(resultado.dados["qr_code_base64"])
        self.assertEqual(resultado.dados["mp_payment_id"], "")
