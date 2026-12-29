"""Adaptadores multi-gateway: conta da academia, metodos reais.

Cada academia escolhe o gateway dela para nao engessar nem
perder cliente: Mercado Pago (OAuth), Asaas, PagBank, Pagar.me,
Stripe (Connect) ou banco direto (Pix pela chave da academia,
sem intermediario). Cartao nos gateways sem tokenizacao propria
na tela vai por checkout hospedado do provedor: numero de
cartao nunca passa pelo WayGym. Metodo que o gateway nao suporta
recusa com mensagem honesta, nunca finge.
"""

import base64
import logging
import re
import unicodedata
from decimal import Decimal

import requests
from django.conf import settings

from ..core.servicos import ErroDominio
from .metodos import ClienteHttp

logger = logging.getLogger(__name__)

# Matriz honesta de suporte por gateway.
SUPORTE = {
    "mercadopago": {"pix_manual", "pix_automatico",
                    "cartao_recorrente", "boleto_hibrido",
                    "cartao_parcelado", "baixa_manual"},
    "asaas": {"pix_manual", "pix_automatico", "cartao_recorrente",
              "boleto_hibrido", "cartao_parcelado", "baixa_manual"},
    "pagbank": {"pix_manual", "boleto_hibrido",
                "cartao_parcelado", "baixa_manual"},
    "pagarme": {"pix_manual", "cartao_recorrente",
                "boleto_hibrido", "cartao_parcelado",
                "baixa_manual"},
    "stripe": {"pix_manual", "cartao_recorrente",
               "boleto_hibrido", "cartao_parcelado",
               "baixa_manual"},
    "banco_direto": {"pix_manual", "pix_automatico",
                     "boleto_hibrido", "baixa_manual"},
}
ROTULOS = {
    "mercadopago": "Mercado Pago", "asaas": "Asaas",
    "pagbank": "PagBank", "pagarme": "Pagar.me",
    "stripe": "Stripe", "banco_direto": "Banco direto (Pix)",
}


def centavos(valor):
    return int((Decimal(str(valor)) * 100).to_integral_value())


def _recusa(gateway, metodo):
    raise ErroDominio(
        f"{ROTULOS.get(gateway, gateway)} não oferece "
        f"{metodo.replace('_', ' ')} nesta integração. Escolha "
        "outra forma de pagamento ou fale com a administração.",
        status=403)


# -- Banco direto: BR Code Pix estatico com valor ----------------

def _tlv(campo, valor):
    return f"{campo}{len(valor):02d}{valor}"


def _crc16(payload):
    crc = 0xFFFF
    for byte in payload.encode("ascii"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF \
                if crc & 0x8000 else (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def _ascii(texto, limite):
    limpo = unicodedata.normalize("NFKD", texto or "")
    limpo = limpo.encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9 ]", "", limpo).strip()[:limite] \
        or "ACADEMIA"


def _cpf_valido(digitos):
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(int(digitos[i]) * (tamanho + 1 - i)
                   for i in range(tamanho))
        if (soma * 10) % 11 % 10 != int(digitos[tamanho]):
            return False
    return True


def _telefone_br(digitos):
    """DDD + numero (10/11 digitos), com ou sem o 55 na frente."""
    nacional = digitos[2:] if digitos.startswith("55") \
        and len(digitos) in (12, 13) else digitos
    if len(nacional) not in (10, 11):
        return None
    if not 11 <= int(nacional[:2]) <= 99:
        return None
    if len(nacional) == 11 and nacional[2] != "9":
        return None
    if len(nacional) == 10 and nacional[2] not in "23456789":
        return None
    return "+55" + nacional


def normalizar_chave_pix(chave):
    """Chave Pix nos formatos que o DICT aceita, ou recusa clara.

    Celular digitado so com DDD+numero ganha o +55 automatico
    (sem +55 o banco nao encontra a chave); quem ja digitou
    55/+55 nao duplica. CPF de 11 digitos continua CPF: so vira
    telefone o numero com cara de celular (DDD + 9...) que nao
    fecha como CPF, ou formatado com parenteses.
    """
    original = str(chave or "").strip()
    chave = re.sub(r"\s+", "", original)
    digitos = re.sub(r"\D", "", chave)
    if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", chave):
        return chave.lower()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", chave):
        return chave.lower()
    if chave.startswith("+"):
        telefone = _telefone_br(digitos) \
            if re.fullmatch(r"\+[\d()\-]+", chave) else None
        if telefone:
            return telefone
    elif re.fullmatch(r"[\d()\-]+", chave):
        # 55 na frente sem o + tambem e telefone, nao documento.
        if len(digitos) in (12, 13) and digitos.startswith("55"):
            telefone = _telefone_br(digitos)
            if telefone:
                return telefone
        if "(" in chave and len(digitos) in (10, 11):
            telefone = _telefone_br(digitos)
            if telefone:
                return telefone
        if len(digitos) == 10:
            telefone = _telefone_br(digitos)
            if telefone:
                return telefone
        if len(digitos) == 11 and "." not in chave \
                and not _cpf_valido(digitos):
            telefone = _telefone_br(digitos)
            if telefone:
                return telefone
    if len(digitos) in (11, 14) and re.fullmatch(r"[\d.\-/]+", chave):
        return digitos
    raise ErroDominio(
        "Confira a chave Pix da academia em Financeiro: use celular "
        "(+55 DDD numero), CPF/CNPJ, e-mail ou chave aleatória.",
        status=400)


def br_code_pix(chave, nome, cidade, valor, txid):
    """Payload Pix copia-e-cola (EMV/BR Code) direto na chave.

    Nome/cidade sao os reais do recebedor: sem eles recusa, nunca
    inventa (banco do aluno confere com o titular da chave).
    """
    chave = normalizar_chave_pix(chave)
    if len(chave) > 77:
        raise ErroDominio("Chave Pix longa demais para o QR Code.",
                          status=400)
    nome_limpo = _ascii(nome, 25)
    cidade_limpa = _ascii(cidade, 15)
    if nome_limpo == "ACADEMIA" and not (nome or "").strip():
        raise ErroDominio(
            "Pix aguarda a academia informar o nome do recebedor "
            "em Financeiro.", status=403)
    if not (cidade or "").strip():
        raise ErroDominio(
            "Pix aguarda a academia informar a cidade do recebedor "
            "em Financeiro.", status=403)
    try:
        valor_decimal = Decimal(str(valor)).quantize(Decimal("0.01"))
    except Exception:
        valor_decimal = Decimal("0")
    if valor_decimal <= 0:
        raise ErroDominio("Valor do Pix não definido.", status=400)
    conta = _tlv("00", "br.gov.bcb.pix") + _tlv("01", chave)
    txid_limpo = re.sub(r"[^A-Za-z0-9]", "", txid or "")[:25] or "***"
    payload = (
        _tlv("00", "01") + _tlv("26", conta)
        + _tlv("52", "0000") + _tlv("53", "986")
        + _tlv("54", f"{valor_decimal:.2f}")
        + _tlv("58", "BR")
        + _tlv("59", nome_limpo)
        + _tlv("60", cidade_limpa)
        + _tlv("62", _tlv("05", txid_limpo))
        + "6304")
    return payload + _crc16(payload)


def qr_png_base64(payload):
    """Imagem QR do mesmo payload copia-e-cola, sem divergencia."""
    import io

    import segno

    buffer = io.BytesIO()
    segno.make(payload, error="m").save(
        buffer, kind="png", scale=6, border=2,
        dark="#111827", light="#ffffff")
    return base64.b64encode(buffer.getvalue()).decode()


# -- Clientes por gateway -----------------------------------------

class AsaasCliente(ClienteHttp):
    def __init__(self, api_key, ambiente="teste", transporte=None):
        base = ("https://api.asaas.com/v3" if ambiente == "producao"
                else "https://api-sandbox.asaas.com/v3")
        super().__init__(base, {"access_token": api_key,
                                "User-Agent": "WayGym/1.0"},
                         transporte=transporte)

    def testar(self):
        return self.chamar("GET", "/finance/balance")

    def _cliente(self, aluno):
        existentes = self.chamar(
            "GET", "/customers?externalReference="
            f"aluno-{aluno['cod_aluno']}")
        lista = existentes.get("data") or []
        if lista and lista[0].get("id"):
            return lista[0]["id"]
        dados = self.chamar("POST", "/customers", {
            "name": aluno["nome_completo"], "email": aluno["email"],
            "cpfCnpj": aluno["documento"] or None,
            "externalReference": f"aluno-{aluno['cod_aluno']}"})
        return dados["id"]

    def cobrar(self, metodo, aluno, valor, referencia, dados):
        cliente = self._cliente(aluno)
        if metodo == "cartao_recorrente":
            # Assinatura mensal real: Asaas gera a cobranca de
            # cada ciclo e o aluno paga na fatura (cartao/Pix/
            # boleto); webhook baixa pela externalReference.
            assinatura = self.chamar("POST", "/subscriptions", {
                "customer": cliente, "billingType": "UNDEFINED",
                "nextDueDate": dados["vencimento"],
                "value": float(Decimal(str(valor))),
                "cycle": "MONTHLY", "description": "Mensalidade",
                "externalReference": referencia})
            resultado = {"provedor_id": assinatura.get("id", ""),
                         "url": ""}
            try:
                cobrancas = self.chamar(
                    "GET",
                    f"/subscriptions/{assinatura['id']}/payments")
                lista = cobrancas.get("data") or []
                if lista:
                    resultado["provedor_id"] = lista[0].get(
                        "id", resultado["provedor_id"])
                    resultado["url"] = lista[0].get(
                        "invoiceUrl", "")
            except ErroDominio:
                pass
            return resultado
        tipo = {"pix_manual": "PIX", "boleto_hibrido": "BOLETO",
                "cartao_parcelado": "CREDIT_CARD"}.get(metodo)
        if tipo is None:
            _recusa("asaas", metodo)
        corpo = {"customer": cliente, "billingType": tipo,
                 "value": float(Decimal(str(valor))),
                 "dueDate": dados["vencimento"],
                 "description": "Mensalidade",
                 "externalReference": referencia}
        if metodo == "cartao_parcelado":
            corpo["installmentCount"] = int(dados.get("parcelas") or 1)
            corpo["totalValue"] = corpo.pop("value")
        cobranca = self.chamar("POST", "/payments", corpo)
        resultado = {"provedor_id": cobranca.get("id", ""),
                     "url": cobranca.get("invoiceUrl", "")}
        if metodo in ("pix_manual", "boleto_hibrido") \
                and cobranca.get("id"):
            try:
                qr = self.chamar(
                    "GET", f"/payments/{cobranca['id']}/pixQrCode")
                resultado["qr_code"] = qr.get("payload", "")
                resultado["qr_code_base64"] = qr.get("encodedImage", "")
            except ErroDominio:
                pass
        if metodo == "boleto_hibrido":
            resultado["boleto_url"] = cobranca.get("bankSlipUrl", "")
        return resultado


class PagBankCliente(ClienteHttp):
    def testar(self):
        return self.chamar("GET", "/orders?reference_id=waygym-teste")

    def __init__(self, token, ambiente="teste", transporte=None):
        base = ("https://api.pagseguro.com" if ambiente == "producao"
                else "https://sandbox.api.pagseguro.com")
        super().__init__(base, {"Authorization": f"Bearer {token}"},
                         transporte=transporte)

    def cobrar(self, metodo, aluno, valor, referencia, dados):
        if metodo == "cartao_recorrente":
            _recusa("pagbank", metodo)
        corpo = {
            "reference_id": referencia,
            "customer": {"name": aluno["nome_completo"],
                         "email": aluno["email"],
                         "tax_id": aluno["documento"]},
            "items": [{"name": "Mensalidade", "quantity": 1,
                       "unit_amount": centavos(valor)}],
            "notification_urls": [dados["notification_url"]] \
                if dados.get("notification_url") else [],
        }
        if metodo == "pix_manual":
            corpo["qr_codes"] = [{
                "amount": {"value": centavos(valor)},
                "expiration_date":
                    f"{dados.get('vencimento')}T23:59:59-03:00"
                    if dados.get("vencimento") else None}]
        elif metodo == "boleto_hibrido":
            endereco = dados.get("endereco") or {}
            corpo["charges"] = [{
                "reference_id": referencia,
                "description": "Mensalidade",
                "amount": {"value": centavos(valor),
                           "currency": "BRL"},
                "payment_method": {
                    "type": "BOLETO",
                    "boleto": {
                        "due_date": dados["vencimento"],
                        "holder": {
                            "name": aluno["nome_completo"],
                            "tax_id": aluno["documento"],
                            "email": aluno["email"],
                            "address": endereco}}}}]
        elif metodo == "cartao_parcelado":
            # Checkout hospedado: cartao digitado no PagBank.
            checkout = self.chamar("POST", "/checkouts", {
                "reference_id": referencia,
                "customer": corpo["customer"],
                "items": corpo["items"],
                "payment_methods": [{"type": "CREDIT_CARD"}],
                "payment_methods_configs": [{
                    "type": "CREDIT_CARD",
                    "config_options": [{
                        "option": "INSTALLMENTS_LIMIT",
                        "value": str(dados.get("parcelas") or 12)}]}],
                "notification_urls": corpo["notification_urls"],
            })
            url = next((link.get("href", "") for link in
                        checkout.get("links", [])
                        if link.get("rel") == "PAY"), "")
            return {"provedor_id": checkout.get("id", ""), "url": url}
        else:
            _recusa("pagbank", metodo)
        pedido = self.chamar("POST", "/orders", corpo)
        resultado = {"provedor_id": pedido.get("id", "")}
        for qr in pedido.get("qr_codes", []) or []:
            resultado["qr_code"] = qr.get("text", "")
        for cobranca in pedido.get("charges", []) or []:
            metodo_pag = cobranca.get("payment_method") or {}
            boleto = metodo_pag.get("boleto") or {}
            resultado["boleto_url"] = boleto.get("url", "") or next(
                (link.get("href", "") for link in
                 cobranca.get("links", [])
                 if "BOLETO" in str(link.get("rel", ""))), "")
            if cobranca.get("qr_code"):
                resultado["qr_code"] = cobranca["qr_code"].get("text", "")
        return resultado


class PagarMeCliente(ClienteHttp):
    def testar(self):
        return self.chamar("GET", "/customers?size=1")

    def __init__(self, secret_key, ambiente="teste", transporte=None):
        basico = base64.b64encode(
            f"{secret_key}:".encode()).decode()
        super().__init__(
            "https://api.pagar.me/core/v5",
            {"Authorization": f"Basic {basico}"},
            transporte=transporte)

    def cobrar(self, metodo, aluno, valor, referencia, dados):
        cliente = {"name": aluno["nome_completo"],
                   "email": aluno["email"],
                   "document": aluno["documento"],
                   "document_type": "CNPJ"
                   if len(aluno["documento"] or "") == 14 else "CPF",
                   "type": "individual"}
        if metodo == "cartao_recorrente":
            plano = self.chamar("POST", "/plans", {
                "name": "Mensalidade", "interval": "month",
                "interval_count": 1, "billing_type": "prepaid",
                "payment_methods": ["credit_card"],
                "items": [{"name": "Mensalidade", "quantity": 1,
                           "pricing_scheme": {
                               "price": centavos(valor)}}]})
            link = self.chamar("POST", "/paymentlinks", {
                "name": "Mensalidade recorrente",
                "type": "subscription", "plan_id": plano["id"],
                "order_code": referencia,
                "payment_settings": {
                    "accepted_payment_methods": ["credit_card"]}})
            return {"provedor_id": link.get("id", ""),
                    "url": link.get("url", "")}
        pagamento = {"pix_manual": {"payment_method": "pix",
                                    "pix": {"expires_in": 86400}},
                     "boleto_hibrido": {
                         "payment_method": "boleto",
                         "boleto": {"due_at": dados["vencimento"]}},
                     "cartao_parcelado": None}.get(metodo)
        if metodo == "cartao_parcelado":
            link = self.chamar("POST", "/paymentlinks", {
                "name": "Mensalidade",
                "type": "order", "order_code": referencia,
                "cart_settings": {"items": [{
                    "name": "Mensalidade", "amount": centavos(valor),
                    "default_quantity": 1}]},
                "payment_settings": {
                    "accepted_payment_methods": ["credit_card"],
                    "credit_card_settings": {
                        "installments": [{
                            "number": int(dados.get("parcelas") or 1),
                            "total": centavos(valor)}]}}})
            return {"provedor_id": link.get("id", ""),
                    "url": link.get("url", "")}
        if pagamento is None:
            _recusa("pagarme", metodo)
        pedido = self.chamar("POST", "/orders", {
            "code": referencia, "customer": cliente,
            "metadata": {"referencia": referencia},
            "items": [{"amount": centavos(valor), "description":
                       "Mensalidade", "quantity": 1}],
            "payments": [pagamento]})
        resultado = {"provedor_id": pedido.get("id", "")}
        for cobranca in pedido.get("charges", []) or []:
            transacao = cobranca.get("last_transaction") or {}
            resultado["qr_code"] = transacao.get("qr_code", "")
            resultado["boleto_url"] = transacao.get("pdf", "")
            resultado["linha_digitavel"] = transacao.get("line", "")
        return resultado


class StripeCliente:
    """Stripe Connect: plataforma cobra na conta da academia."""

    def __init__(self, conta_conectada="", token_academia="",
                 transporte=None):
        self.conta = conta_conectada
        self.chave = (settings.STRIPE_PLATFORM_SECRET_KEY
                      or token_academia)
        self._transporte = transporte or requests.post
        self._transporte_get = transporte

    def _post(self, caminho, dados):
        cabecalhos = {"Authorization": f"Bearer {self.chave}"}
        if self.conta:
            cabecalhos["Stripe-Account"] = self.conta
        try:
            resposta = self._transporte(
                f"https://api.stripe.com{caminho}", data=dados,
                headers=cabecalhos, timeout=20)
        except Exception:
            logger.exception("Falha de rede chamando Stripe")
            raise ErroDominio(
                "Não foi possível falar com a Stripe agora.",
                status=502)
        try:
            corpo = resposta.json()
        except Exception:
            corpo = {}
        if resposta.status_code >= 400:
            erro = (corpo.get("error") or {}).get("message", "")
            raise ErroDominio(
                "A Stripe recusou: " + (erro or
                f"erro {resposta.status_code}"), status=502)
        return corpo

    def testar(self):
        cabecalhos = {"Authorization": f"Bearer {self.chave}"}
        if self.conta:
            cabecalhos["Stripe-Account"] = self.conta
        try:
            resposta = (self._transporte_get or requests.get)(
                "https://api.stripe.com/v1/account",
                headers=cabecalhos, timeout=20)
        except Exception:
            raise ErroDominio(
                "Não foi possível falar com a Stripe agora.",
                status=502)
        if resposta.status_code >= 400:
            raise ErroDominio(
                "A Stripe recusou a conexão da academia "
                f"(erro {resposta.status_code}).", status=502)
        return resposta.json()

    def cobrar(self, metodo, aluno, valor, referencia, dados):
        metodos = {"pix_manual": "pix", "boleto_hibrido": "boleto",
                   "cartao_parcelado": "card",
                   "cartao_recorrente": "card"}.get(metodo)
        if metodos is None:
            _recusa("stripe", metodo)
        base = (getattr(settings, "ERP_BASE_URL", "") or "").rstrip("/")
        corpo = {
            "mode": "subscription" if metodo == "cartao_recorrente"
                    else "payment",
            "success_url": f"{base}/pagamento/{aluno['cod_aluno']}/metodos/?sessao={{CHECKOUT_SESSION_ID}}",
            "cancel_url": f"{base}/pagamento/{aluno['cod_aluno']}/metodos/",
            "customer_email": aluno["email"],
            "payment_method_types[0]": metodos,
            "line_items[0][price_data][currency]": "brl",
            "line_items[0][price_data][unit_amount]": centavos(valor),
            "line_items[0][price_data][product_data][name]":
                "Mensalidade",
            "line_items[0][quantity]": 1,
            "metadata[referencia]": referencia,
            "client_reference_id": referencia,
        }
        if metodo == "cartao_recorrente":
            corpo["line_items[0][price_data][recurring][interval]"] = \
                "month"
            corpo["subscription_data[metadata][referencia]"] = \
                referencia
        if metodo == "cartao_parcelado":
            corpo["payment_method_options[card][installments]"
                  "[enabled]"] = "true"
            corpo["payment_method_options[card][installments]"
                  "[plan][count]"] = int(dados.get("parcelas") or 1)
            corpo["payment_method_options[card][installments]"
                  "[plan][type]"] = "fixed_count"
        sessao = self._post("/v1/checkout/sessions", corpo)
        return {"provedor_id": sessao.get("id", ""),
                "url": sessao.get("url", "")}


def cliente_para(config, token, transporte=None):
    gateway = config.gateway if config else "mercadopago"
    ambiente = config.ambiente if config else "teste"
    if gateway == "asaas":
        return AsaasCliente(token, ambiente, transporte)
    if gateway == "pagbank":
        return PagBankCliente(token, ambiente, transporte)
    if gateway == "pagarme":
        return PagarMeCliente(token, ambiente, transporte)
    if gateway == "stripe":
        return StripeCliente(
            conta_conectada=getattr(config, "conta_externa_id", ""),
            token_academia=token, transporte=transporte)
    return None
