"""Modalidades de verdade (migration 0020), provedor mockado.

Cartão recorrente cria preapproval com token (nunca número),
parcelado e boleto híbrido criam pagamento na conta da academia,
Pix Automático cria recorrência na API Pix do PSP, webhook baixa
e cancela o gêmeo do híbrido, cancelamento e inadimplência.
"""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.dominios.pagamentos import gateway, servicos_metodos
from aluno.models_plataforma import (
    Academia, AssinaturaAluno, CobrancaAluno, GatewayAcademia)


class RespostaFake:
    def __init__(self, status_code, corpo):
        self.status_code = status_code
        self._corpo = corpo

    def json(self):
        return self._corpo


class TransporteFake:
    """Registra chamadas e responde pela fila de corpos."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def __call__(self, metodo, url, json=None, headers=None,
                 timeout=None):
        self.chamadas.append((metodo, url, json, headers))
        corpo = self.respostas.pop(0) if self.respostas else {}
        status = corpo.pop("_status", 200) \
            if isinstance(corpo, dict) else 200
        return RespostaFake(status, corpo)


class ModalidadesBase(TestCase):
    def setUp(self):
        self.academia = Academia.objects.create(
            nome="Academia Teste", slug="academia-teste",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)
        from aluno.dominios.plataforma.dois_fatores import (
            cifrar_segredo)
        self.config = GatewayAcademia.objects.create(
            academia=self.academia,
            access_token_cifrado=cifrar_segredo("token-academia"),
            public_key="TEST-public",
            pix_manual=True, pix_automatico=True,
            cartao_recorrente=True, boleto_hibrido=True,
            cartao_parcelado=True, baixa_manual=True,
            pix_automatico_psp_url="https://psp.teste",
            pix_automatico_chave="academia@teste.com",
            pix_automatico_token_cifrado=cifrar_segredo("token-psp"))
        self.contexto = ContextoOperacao(
            academia=self.academia, notificar=lambda *a, **k: 1)
        aluno = {"nome": "Ana", "sobrenome": "Souza",
                 "email": "ana@teste.com", "cpf": "52998224725"}
        plano = {"Cod_plano": 1, "valor_mensalidade": "149.90"}
        patcher1 = mock.patch.object(
            servicos_metodos.base, "_linha", return_value=aluno)
        patcher2 = mock.patch.object(
            servicos_metodos, "plano_atual_do_aluno",
            return_value=plano)
        patcher1.start(); patcher2.start()
        self.addCleanup(patcher1.stop)
        self.addCleanup(patcher2.stop)


class CartaoRecorrenteTests(ModalidadesBase):
    def test_autoriza_preapproval_e_cancela(self):
        transporte = TransporteFake(
            {"last_four_digits": "4242",
             "payment_method": {"id": "visa"}},
            {"id": "pre-1", "status": "authorized"},
            {"id": "pre-1", "status": "cancelled"})
        resultado = servicos_metodos.autorizar_cartao_recorrente(
            self.contexto, 7, {"card_token_id": "tok-1"},
            transporte=transporte)
        metodo, url, corpo, _h = transporte.chamadas[1]
        self.assertEqual((metodo, url),
                         ("POST", "https://api.mercadopago.com/preapproval"))
        self.assertEqual(corpo["card_token_id"], "tok-1")
        self.assertEqual(corpo["status"], "authorized")
        self.assertEqual(
            corpo["auto_recurring"]["transaction_amount"], 149.90)
        self.assertNotIn("card_number", str(corpo))
        assinatura = AssinaturaAluno.objects.get(
            pk=resultado.dados["assinatura_id"])
        self.assertEqual(assinatura.status, "ativa")
        self.assertEqual(
            (assinatura.cartao_bandeira, assinatura.cartao_final),
            ("visa", "4242"))
        servicos_metodos.cancelar_assinatura(
            self.contexto, 7, assinatura.pk, transporte=transporte)
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "cancelada")
        self.assertEqual(transporte.chamadas[2][2],
                         {"status": "cancelled"})

    def test_recusa_do_provedor_e_honesta(self):
        transporte = TransporteFake(
            {"last_four_digits": "4242"},
            {"_status": 400, "message": "card_token_id invalid"})
        with self.assertRaises(ErroDominio) as ctx:
            servicos_metodos.autorizar_cartao_recorrente(
                self.contexto, 7, {"card_token_id": "tok-x"},
                transporte=transporte)
        self.assertIn("card_token_id invalid", ctx.exception.mensagem)
        self.assertFalse(AssinaturaAluno.objects.exists())

    @override_settings(ERP_BASE_URL="https://staging.teste")
    def test_preapproval_leva_back_url(self):
        transporte = TransporteFake(
            {"last_four_digits": "4242"},
            {"id": "pre-2", "status": "authorized"})
        servicos_metodos.autorizar_cartao_recorrente(
            self.contexto, 7, {"card_token_id": "tok-1"},
            transporte=transporte)
        corpo = transporte.chamadas[1][2]
        self.assertEqual(corpo["back_url"], "https://staging.teste/")

    def test_credencial_teste_recusa_com_orientacao(self):
        # Assinaturas nao emite credencial de teste: TEST- no
        # /preapproval vira "Resource not found" no provedor.
        from aluno.dominios.plataforma.dois_fatores import (
            cifrar_segredo)
        self.config.access_token_cifrado = cifrar_segredo(
            "TEST-token")
        self.config.save()
        transporte = TransporteFake()
        with self.assertRaises(ErroDominio) as ctx:
            servicos_metodos.autorizar_cartao_recorrente(
                self.contexto, 7, {"card_token_id": "tok-1"},
                transporte=transporte)
        self.assertIn("conta vendedora de teste",
                      ctx.exception.mensagem)
        self.assertEqual(transporte.chamadas, [])
        self.assertFalse(AssinaturaAluno.objects.exists())

    def test_resource_not_found_vira_orientacao(self):
        transporte = TransporteFake(
            {"last_four_digits": "4242"},
            {"_status": 404, "message": "Resource not found"})
        with self.assertRaises(ErroDominio) as ctx:
            servicos_metodos.autorizar_cartao_recorrente(
                self.contexto, 7, {"card_token_id": "tok-1"},
                transporte=transporte)
        self.assertIn("comprador de teste", ctx.exception.mensagem)
        self.assertFalse(AssinaturaAluno.objects.exists())

    def test_sem_conta_conectada_recusa(self):
        self.config.access_token_cifrado = ""
        self.config.save()
        with self.assertRaises(ErroDominio) as ctx:
            servicos_metodos.autorizar_cartao_recorrente(
                self.contexto, 7, {"card_token_id": "tok-1"},
                transporte=TransporteFake())
        self.assertIn("conectar a conta", ctx.exception.mensagem)


class PixAutomaticoTests(ModalidadesBase):
    def test_cria_recorrencia_e_cobranca_do_ciclo(self):
        transporte = TransporteFake(
            {"idRec": "rec-1", "status": "CRIADA",
             "dadosQR": {"pixCopiaECola": "000201pixauto"}},
            {"status": "ATIVA"})
        resultado = servicos_metodos.autorizar_pix_automatico(
            self.contexto, 7, {}, transporte=transporte)
        self.assertEqual(resultado.dados["qr_code"], "000201pixauto")
        self.assertEqual(transporte.chamadas[0][1],
                         "https://psp.teste/rec")
        assinatura = AssinaturaAluno.objects.get(
            pk=resultado.dados["assinatura_id"])
        assinatura.status = "ativa"
        assinatura.proxima_cobranca = timezone.localdate() \
            + timedelta(days=5)
        assinatura.save()
        enviadas = servicos_metodos.gerar_cobrancas_pix_automatico(
            self.academia.pk, transporte=transporte)
        self.assertEqual(enviadas, 1)
        self.assertIn("/cobr/", transporte.chamadas[1][1])
        self.assertTrue(CobrancaAluno.objects.filter(
            metodo="pix_automatico", status="pendente").exists())


class ParceladoEBoletoTests(ModalidadesBase):
    def test_parcelado_aprovado_registra_recibo(self):
        transporte = TransporteFake(
            {"id": 111, "status": "approved"})
        resultado = servicos_metodos.pagar_cartao_parcelado(
            self.contexto, 7,
            {"card_token_id": "tok", "payment_method_id": "visa",
             "parcelas": 3}, transporte=transporte)
        self.assertEqual(resultado.dados["status"], "paga")
        corpo = transporte.chamadas[0][2]
        self.assertEqual(corpo["installments"], 3)
        self.assertEqual(corpo["token"], "tok")
        cobranca = CobrancaAluno.objects.get(
            pk=resultado.dados["cobranca_id"])
        self.assertIsNotNone(cobranca.pago_em)

    def test_boleto_hibrido_e_webhook_cancela_gemeo(self):
        transporte = TransporteFake(
            {"id": 222, "status": "pending",
             "external_resource_url": "https://mp/boleto",
             "transaction_details": {"barcode": "23790"}},
            {"id": 333, "status": "pending",
             "point_of_interaction": {"transaction_data": {
                 "qr_code": "000201pix", "qr_code_base64": "abc"}}},
            {"id": 222, "status": "cancelled"})
        resultado = servicos_metodos.emitir_boleto_hibrido(
            self.contexto, 7,
            {"cep": "90000000", "rua": "Rua A", "numero": "10",
             "bairro": "Centro", "cidade": "Porto Alegre",
             "uf": "RS"}, transporte=transporte)
        self.assertEqual(resultado.dados["qr_code"], "000201pix")
        self.assertEqual(resultado.dados["boleto_url"],
                         "https://mp/boleto")
        # Pix pago pelo webhook: baixa e cancela o boleto gemeo.
        servicos_metodos.processar_evento_cobranca(
            {"status": "approved", "transaction_amount": 149.90},
            "333", transporte=transporte)
        cobranca = CobrancaAluno.objects.get(
            pk=resultado.dados["cobranca_id"])
        self.assertEqual(cobranca.status, "paga")
        self.assertEqual(transporte.chamadas[2][0], "PUT")
        self.assertIn("/v1/payments/222", transporte.chamadas[2][1])
        # Repetir webhook nao muda nem cancela de novo.
        servicos_metodos.processar_evento_cobranca(
            {"status": "approved", "transaction_amount": 149.90},
            "333", transporte=transporte)
        self.assertEqual(len(transporte.chamadas), 3)

    def test_baixa_manual_e_inadimplencia(self):
        resultado = servicos_metodos.baixa_manual(
            self.contexto, 7, {})
        self.assertEqual(resultado.dados["status"], "paga")
        CobrancaAluno.objects.create(
            academia=self.academia, cod_aluno=8,
            metodo="boleto_hibrido", valor=Decimal("149.90"),
            vencimento=timezone.localdate() - timedelta(days=2),
            status="pendente", referencia_externa="ref-vencida")
        dados = servicos_metodos.inadimplencia(self.academia.pk)
        self.assertEqual(len(dados["cobrancas"]), 1)


class GatewayMetodosTests(ModalidadesBase):
    def test_todos_implementados(self):
        self.assertEqual(
            gateway.METODOS_IMPLEMENTADOS,
            {"pix_manual", "pix_automatico", "cartao_recorrente",
             "boleto_hibrido", "cartao_parcelado", "baixa_manual"})
        for metodo in gateway.METODOS_IMPLEMENTADOS:
            gateway.exigir_metodo(self.academia.pk, metodo)
