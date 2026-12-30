"""Clientes dos provedores das modalidades de pagamento.

Cartão recorrente, cartão parcelado e boleto híbrido rodam na
conta Mercado Pago da academia (APIs oficiais: ``/preapproval``
para assinatura com ``card_token_id`` tokenizado no navegador e
``/v1/payments`` para pagamento avulso). Pix Automático não é
oferecido pelo Mercado Pago em Assinaturas (documentação oficial
de métodos por país), então roda na API Pix padrão do Banco
Central (``/rec`` + ``/cobr``) no PSP da própria academia.

Nenhum número de cartão passa por aqui: só o token de uso único
gerado no navegador pela biblioteca do Mercado Pago. Recusa do
provedor vira mensagem honesta com o motivo, sem inventar
aprovação nem habilitação.
"""

import logging
import uuid
from decimal import Decimal

import requests
from django.conf import settings

from ..core.servicos import ErroDominio

logger = logging.getLogger(__name__)

MP_API = "https://api.mercadopago.com"
TIMEOUT = 20


def _mensagem_provedor(corpo, padrao):
    if isinstance(corpo, dict):
        for chave in ("message", "error", "detail", "title"):
            valor = corpo.get(chave)
            if isinstance(valor, str) and valor.strip():
                return valor.strip()[:300]
        causas = corpo.get("cause")
        if isinstance(causas, list) and causas:
            primeira = causas[0]
            if isinstance(primeira, dict):
                texto = (primeira.get("description")
                         or primeira.get("code"))
                if texto:
                    return str(texto)[:300]
    return padrao


class ClienteHttp:
    """HTTP JSON com erro honesto; ``transporte`` injetável p/ teste."""

    def __init__(self, base, cabecalhos, transporte=None):
        self.base = base.rstrip("/")
        self.cabecalhos = dict(cabecalhos)
        self._transporte = transporte or requests.request

    def chamar(self, metodo, caminho, corpo=None, idempotencia=None):
        cabecalhos = dict(self.cabecalhos)
        cabecalhos["Content-Type"] = "application/json"
        if idempotencia:
            cabecalhos["X-Idempotency-Key"] = idempotencia
        try:
            resposta = self._transporte(
                metodo, f"{self.base}{caminho}", json=corpo,
                headers=cabecalhos, timeout=TIMEOUT)
        except Exception:
            logger.exception("Falha de rede chamando provedor")
            raise ErroDominio(
                "Não foi possível falar com o provedor de "
                "pagamento agora. Tente de novo em alguns minutos.",
                status=502)
        try:
            dados = resposta.json()
        except Exception:
            dados = {}
        if resposta.status_code >= 400:
            logger.warning(
                "Provedor recusou %s %s: status %s %s",
                metodo, caminho, resposta.status_code,
                _mensagem_provedor(dados, "sem mensagem"))
            raise ErroDominio(
                "O provedor recusou: "
                + _mensagem_provedor(
                    dados, f"erro {resposta.status_code}"),
                status=502,
                dados={"provedor_status": resposta.status_code})
        return dados if isinstance(dados, (dict, list)) else {}


class MercadoPagoCliente(ClienteHttp):
    def __init__(self, access_token, transporte=None):
        super().__init__(
            MP_API,
            {"Authorization": f"Bearer {access_token}"},
            transporte=transporte)

    def testar(self):
        return self.chamar("GET", "/users/me")

    # -- Cartão recorrente: assinatura sem plano associado -------
    def criar_assinatura_cartao(self, *, valor, email, card_token_id,
                                referencia, descricao, inicio,
                                notification_url="", back_url=""):
        corpo = {
            "reason": descricao[:200],
            "external_reference": referencia,
            "payer_email": email,
            "card_token_id": card_token_id,
            "auto_recurring": {
                "frequency": 1,
                "frequency_type": "months",
                "start_date": inicio,
                "transaction_amount": float(Decimal(str(valor))),
                "currency_id": "BRL",
            },
            "status": "authorized",
        }
        if notification_url:
            corpo["notification_url"] = notification_url
        if back_url:
            # Contrato oficial de Assinaturas sem plano com
            # pagamento autorizado exige back_url.
            corpo["back_url"] = back_url
        return self.chamar("POST", "/preapproval", corpo)

    def consultar_token_cartao(self, card_token_id):
        """Bandeira/final do cartao tokenizado (nunca o numero)."""
        return self.chamar(
            "GET", f"/v1/card_tokens/{card_token_id}")

    def consultar_assinatura(self, preapproval_id):
        return self.chamar("GET", f"/preapproval/{preapproval_id}")

    def cancelar_assinatura(self, preapproval_id):
        return self.chamar(
            "PUT", f"/preapproval/{preapproval_id}",
            {"status": "cancelled"})

    def pausar_assinatura(self, preapproval_id, pausar=True):
        return self.chamar(
            "PUT", f"/preapproval/{preapproval_id}",
            {"status": "paused" if pausar else "authorized"})

    def estornar_pagamento(self, payment_id, referencia):
        """Estorna pagamento aprovado (duplicidade de ciclo)."""
        return self.chamar(
            "POST", f"/v1/payments/{payment_id}/refunds", {},
            idempotencia=str(uuid.uuid5(
                uuid.NAMESPACE_URL, referencia)))

    def cobrancas_da_assinatura(self, preapproval_id):
        dados = self.chamar(
            "GET",
            f"/authorized_payments/search?preapproval_id="
            f"{preapproval_id}")
        resultados = dados.get("results")
        return resultados if isinstance(resultados, list) else []

    # -- Cartao salvo: cobrar o ciclo vencido na hora ------------
    # Assinaturas nao tem endpoint para antecipar/gerar a
    # cobranca do ciclo: o Mercado Pago gera na data agendada,
    # as vezes horas depois. O botao do admin cobra o ciclo ja
    # vencido pelo cartao salvo do cliente (token novo a partir
    # do card_id, sem CVV e sem numero passar pelo WayGym).
    def buscar_clientes(self, email):
        from urllib.parse import quote
        dados = self.chamar(
            "GET", "/v1/customers/search?email="
            + quote(email or "", safe=""))
        resultados = dados.get("results") \
            if isinstance(dados, dict) else []
        return resultados if isinstance(resultados, list) else []

    def cartoes_do_cliente(self, customer_id):
        dados = self.chamar(
            "GET", f"/v1/customers/{customer_id}/cards")
        return dados if isinstance(dados, list) else []

    def token_cartao_salvo(self, card_id, customer_id):
        # Contrato do provedor: token de cartao salvo pede
        # card_id E customer_id; so o card_id e recusado e o
        # disparo nao cobrava nada (2026-12-30).
        return self.chamar(
            "POST", "/v1/card_tokens",
            {"card_id": str(card_id),
             "customer_id": str(customer_id)})

    def cobrar_cartao_salvo(self, *, valor, token,
                            payment_method_id, customer_id, email,
                            referencia, descricao, assinatura_id,
                            vencimento_iso, notification_url="",
                            issuer_id=None):
        corpo = {
            "transaction_amount": float(Decimal(str(valor))),
            "installments": 1,
            "token": token,
            "payment_method_id": payment_method_id,
            "description": descricao[:200],
            "external_reference": referencia,
            "capture": True,
            # Pagador salvo vai so pelo id do customer: e-mail
            # junto faz o provedor recusar a cobranca do
            # cartao salvo.
            "payer": {"id": str(customer_id),
                      "type": "customer"},
            "point_of_interaction": {
                "type": "CREDENTIAL_ON_FILE",
                "sub_type": "recurring",
                "transaction_data": {
                    "first_transaction": False,
                    "storage": "stored",
                    "transaction_initiator": "merchant",
                    "subscription_id": str(assinatura_id),
                    "invoice_period": {"period": 1,
                                       "type": "monthly"},
                    "billing_date": vencimento_iso,
                },
            },
        }
        if issuer_id:
            corpo["issuer_id"] = str(issuer_id)
        if notification_url:
            corpo["notification_url"] = notification_url
        return self.chamar(
            "POST", "/v1/payments", corpo,
            idempotencia=str(uuid.uuid5(
                uuid.NAMESPACE_URL, referencia)))

    # -- Pagamento avulso: parcelado e boleto --------------------
    def pagar_cartao(self, *, valor, parcelas, token, payment_method_id,
                     issuer_id, email, documento, referencia,
                     descricao, notification_url=""):
        corpo = {
            "transaction_amount": float(Decimal(str(valor))),
            "installments": int(parcelas),
            "token": token,
            "payment_method_id": payment_method_id,
            "description": descricao[:200],
            "external_reference": referencia,
            "payer": {
                "email": email,
                "identification": documento,
            },
        }
        if issuer_id:
            corpo["issuer_id"] = str(issuer_id)
        if notification_url:
            corpo["notification_url"] = notification_url
        return self.chamar(
            "POST", "/v1/payments", corpo,
            idempotencia=str(uuid.uuid5(
                uuid.NAMESPACE_URL, referencia)))

    def emitir_boleto(self, *, valor, email, nome, sobrenome,
                      documento, endereco, referencia, descricao,
                      vencimento_iso, notification_url=""):
        corpo = {
            "transaction_amount": float(Decimal(str(valor))),
            "payment_method_id": "bolbradesco",
            "description": descricao[:200],
            "external_reference": referencia,
            "date_of_expiration": vencimento_iso,
            "payer": {
                "email": email,
                "first_name": nome,
                "last_name": sobrenome,
                "identification": documento,
                "address": endereco,
            },
        }
        if notification_url:
            corpo["notification_url"] = notification_url
        return self.chamar(
            "POST", "/v1/payments", corpo,
            idempotencia=str(uuid.uuid5(
                uuid.NAMESPACE_URL, referencia + ":boleto")))

    def emitir_pix(self, *, valor, email, documento, referencia,
                   descricao, notification_url="",
                   vencimento_iso=""):
        corpo = {
            "transaction_amount": float(Decimal(str(valor))),
            "payment_method_id": "pix",
            "description": descricao[:200],
            "external_reference": referencia,
            "payer": {"email": email, "identification": documento},
        }
        if vencimento_iso:
            # O QR gemeo do boleto expira junto com o boleto:
            # contador na tela e cancelamento ao expirar valem
            # para os dois lados da mesma cobranca.
            corpo["date_of_expiration"] = vencimento_iso
        if notification_url:
            corpo["notification_url"] = notification_url
        return self.chamar(
            "POST", "/v1/payments", corpo,
            idempotencia=str(uuid.uuid5(
                uuid.NAMESPACE_URL, referencia + ":pix")))

    def consultar_pagamento(self, payment_id):
        return self.chamar("GET", f"/v1/payments/{payment_id}")

    def cancelar_pagamento(self, payment_id):
        return self.chamar(
            "PUT", f"/v1/payments/{payment_id}",
            {"status": "cancelled"})


class PixAutomaticoCliente(ClienteHttp):
    """API Pix do Banco Central no PSP da academia (/rec, /cobr).

    A autorização nasce no app do banco do aluno (jornada por QR
    da recorrência); cada ciclo a academia envia a cobrança
    recorrente e o banco debita no vencimento. Retentativa
    pós-vencimento segue a política da recorrência.
    """

    def __init__(self, base_url, token, transporte=None):
        super().__init__(
            base_url,
            {"Authorization": f"Bearer {token}"},
            transporte=transporte)

    def testar(self):
        try:
            return self.chamar("GET", "/rec/waygym-teste-conexao")
        except ErroDominio as erro:
            # 404 = PSP respondeu e autenticou; so nao existe.
            if erro.dados.get("provedor_status") == 404:
                return {"status": "conectado"}
            raise

    def criar_recorrencia(self, *, contrato, objeto, devedor_cpf,
                          devedor_nome, data_inicial, valor,
                          chave_pix):
        corpo = {
            "vinculo": {
                "contrato": contrato[:35],
                "objeto": objeto[:140],
                "devedor": {"cpf": devedor_cpf, "nome": devedor_nome},
            },
            "calendario": {
                "dataInicial": data_inicial,
                "periodicidade": "MENSAL",
            },
            "valor": {"valorRec": f"{Decimal(str(valor)):.2f}"},
            "politicaRetentativa": "PERMITE_3R_7D",
            "chave": chave_pix,
        }
        return self.chamar("POST", "/rec", corpo)

    def consultar_recorrencia(self, id_rec):
        return self.chamar("GET", f"/rec/{id_rec}")

    def cancelar_recorrencia(self, id_rec):
        return self.chamar(
            "PATCH", f"/rec/{id_rec}", {"status": "CANCELADA"})

    def criar_cobranca(self, *, txid, id_rec, valor, data_vencimento,
                       chave_pix, devedor_cpf, devedor_nome):
        corpo = {
            "idRec": id_rec,
            "valor": {"original": f"{Decimal(str(valor)):.2f}"},
            "calendario": {"dataDeVencimento": data_vencimento},
            "chave": chave_pix,
            "devedor": {"cpf": devedor_cpf, "nome": devedor_nome},
            "ajusteDiaUtil": True,
        }
        return self.chamar("PUT", f"/cobr/{txid}", corpo)

    def retentativa(self, txid, data):
        return self.chamar(
            "POST", f"/cobr/{txid}/retentativa/{data}", {})


def url_notificacao():
    base = (getattr(settings, "ERP_BASE_URL", "") or "").rstrip("/")
    return f"{base}/webhook/" if base else ""


def url_retorno():
    base = (getattr(settings, "ERP_BASE_URL", "") or "").rstrip("/")
    return f"{base}/" if base else ""
