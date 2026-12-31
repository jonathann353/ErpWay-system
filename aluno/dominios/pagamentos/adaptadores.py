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
    # Stripe nao documenta parcelado de cartao para Brasil/BRL
    # (installments oficiais: Mastercard, Mexico e Japao), entao
    # cartao_parcelado recusa honesto em vez de fingir parcela.
    "stripe": {"pix_manual", "cartao_recorrente",
               "boleto_hibrido", "baixa_manual"},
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


def _fim_do_dia_utc(data_iso):
    """Fim do vencimento (23:59:59-03:00) como datetime UTC."""
    from datetime import date, datetime, time, timedelta, timezone
    dia = date.fromisoformat(str(data_iso)[:10])
    fim = datetime.combine(
        dia, time(23, 59, 59),
        tzinfo=timezone(timedelta(hours=-3)))
    return fim.astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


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
        # Contrato oficial: cpfCnpj e obrigatorio ao criar o
        # cliente; sem documento no cadastro recusa claro em vez
        # de mandar null e tomar erro generico do provedor.
        if not (aluno.get("documento") or "").strip():
            raise ErroDominio(
                "Complete o CPF/CNPJ no cadastro para pagar "
                "pelo Asaas.", status=400)
        existentes = self.chamar(
            "GET", "/customers?externalReference="
            f"aluno-{aluno['cod_aluno']}")
        lista = existentes.get("data") or []
        if lista and lista[0].get("id"):
            return lista[0]["id"]
        corpo = {
            "name": aluno["nome_completo"],
            "cpfCnpj": aluno["documento"],
            "externalReference": f"aluno-{aluno['cod_aluno']}"}
        if aluno.get("email"):
            corpo["email"] = aluno["email"]
        dados = self.chamar("POST", "/customers", corpo)
        return dados["id"]

    def cancelar_pagamento(self, pagamento_id, valor=None):
        # DELETE remove a cobranca pendente (nao estorna pago).
        return self.chamar("DELETE", f"/payments/{pagamento_id}")

    def cancelar_assinatura(self, assinatura_id):
        return self.chamar(
            "DELETE", f"/subscriptions/{assinatura_id}")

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
            # A primeira cobranca nasce 40 dias antes do
            # vencimento (padrao Asaas): pode ainda nao existir.
            # Guarda o id da assinatura para cancelar e para o
            # webhook dos ciclos seguintes achar a cobranca.
            resultado = {"provedor_id": assinatura.get("id", ""),
                         "assinatura_id": assinatura.get("id", ""),
                         "provedor_id_secundario":
                             assinatura.get("id", ""),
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
        # GET /orders?reference_id nao e contrato confirmado;
        # consultar um pedido inexistente distingue token valido
        # (404, recurso nao existe) de token recusado (401/403).
        try:
            return self.chamar(
                "GET", "/orders/waygym-teste-conexao")
        except ErroDominio as erro:
            if erro.dados.get("provedor_status") == 404:
                return {"status": "conectado"}
            raise

    def cancelar_pagamento(self, charge_id, valor=None):
        corpo = {"amount": {"value": centavos(valor)}} \
            if valor else {}
        return self.chamar(
            "POST", f"/charges/{charge_id}/cancel", corpo)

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
            endereco = dict(dados.get("endereco") or {})
            # Contrato do modulo oficial PagBank: region junto
            # do region_code e country "BRA" (nao "BR").
            endereco["region"] = endereco.get("region_code", "")
            endereco["country"] = "BRA"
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
                # Checkout notifica o checkout em
                # notification_urls e o pagamento em
                # payment_notification_urls: sem a segunda a
                # baixa do cartao nunca chega.
                "notification_urls": corpo["notification_urls"],
                "payment_notification_urls":
                    corpo["notification_urls"],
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
            # Charge nasce junto do pedido: guarda o id dela
            # para cancelar no provedor depois.
            resultado["provedor_id_secundario"] = \
                cobranca.get("id", "")
            metodo_pag = cobranca.get("payment_method") or {}
            boleto = metodo_pag.get("boleto") or {}
            # URL do boleto vem em charges[].links por media
            # (application/pdf); nao existe boleto.url.
            resultado["boleto_url"] = next(
                (link.get("href", "") for link in
                 cobranca.get("links", []) or []
                 if link.get("media") == "application/pdf"), "")
            resultado["linha_digitavel"] = (
                boleto.get("formatted_barcode")
                or boleto.get("barcode") or "")
            if cobranca.get("qr_code"):
                resultado["qr_code"] = cobranca["qr_code"].get("text", "")
        return resultado


class PagarMeCliente(ClienteHttp):
    def __init__(self, secret_key, ambiente="teste", transporte=None):
        basico = base64.b64encode(
            f"{secret_key}:".encode()).decode()
        self.ambiente = ambiente
        super().__init__(
            "https://api.pagar.me/core/v5",
            {"Authorization": f"Basic {basico}"},
            transporte=transporte)

    def testar(self):
        # Listagem de clientes nao e contrato documentado;
        # consultar pedido inexistente distingue chave valida
        # (404) de chave recusada (401/403).
        try:
            return self.chamar("GET", "/orders/waygym-teste-conexao")
        except ErroDominio as erro:
            if erro.dados.get("provedor_status") == 404:
                return {"status": "conectado"}
            raise

    def _link(self, corpo):
        # Contrato oficial: link em conta de teste vai para
        # sdx-api.pagar.me; producao, api.pagar.me.
        if self.ambiente != "producao":
            base = self.base
            self.base = "https://sdx-api.pagar.me/core/v5"
            try:
                return self.chamar("POST", "/paymentlinks", corpo)
            finally:
                self.base = base
        return self.chamar("POST", "/paymentlinks", corpo)

    def cancelar_pagamento(self, charge_id, valor=None):
        return self.chamar("DELETE", f"/charges/{charge_id}")

    def cancelar_assinatura(self, assinatura_id):
        return self.chamar(
            "DELETE", f"/subscriptions/{assinatura_id}")

    def cobrar(self, metodo, aluno, valor, referencia, dados):
        cliente = {"name": aluno["nome_completo"],
                   "email": aluno["email"],
                   "document": aluno["documento"],
                   "document_type": "CNPJ"
                   if len(aluno["documento"] or "") == 14 else "CPF",
                   "type": "individual",
                   "code": referencia}
        telefone = re.sub(r"\D", "", str(aluno.get("telefone") or ""))
        if telefone.startswith("55") and len(telefone) in (12, 13):
            telefone = telefone[2:]
        if len(telefone) in (10, 11):
            # Pix exige phones no customer (doc oficial).
            cliente["phones"] = {"mobile_phone": {
                "country_code": "55", "area_code": telefone[:2],
                "number": telefone[2:]}}
        if metodo == "cartao_recorrente":
            plano = self.chamar("POST", "/plans", {
                "name": "Mensalidade", "interval": "month",
                "interval_count": 1, "billing_type": "prepaid",
                "payment_methods": ["credit_card"],
                "items": [{"name": "Mensalidade", "quantity": 1,
                           "pricing_scheme": {
                               "price": centavos(valor)}}]})
            # Contrato oficial do link de recorrencia: plan_id
            # dentro de cart_settings.recurrences (nao no topo)
            # e credit_card_settings obrigatorio.
            link = self._link({
                "name": "Mensalidade recorrente",
                "type": "subscription",
                "order_code": referencia,
                "max_paid_sessions": 1,
                "cart_settings": {"recurrences": [{
                    "plan_id": plano["id"],
                    "start_at": dados.get("vencimento")}]},
                "payment_settings": {
                    "accepted_payment_methods": ["credit_card"],
                    "credit_card_settings": {
                        "operation_type": "auth_and_capture"}}})
            return {"provedor_id": link.get("id", ""),
                    "assinatura_id": "",
                    "url": link.get("url", "")}
        if metodo == "cartao_parcelado":
            link = self._link({
                "name": "Mensalidade",
                "type": "order", "order_code": referencia,
                "cart_settings": {"items": [{
                    "name": "Mensalidade", "amount": centavos(valor),
                    "default_quantity": 1}]},
                "payment_settings": {
                    "accepted_payment_methods": ["credit_card"],
                    "credit_card_settings": {
                        "operation_type": "auth_and_capture",
                        "installments": [{
                            "number": int(dados.get("parcelas") or 1),
                            "total": centavos(valor)}]}}})
            return {"provedor_id": link.get("id", ""),
                    "url": link.get("url", "")}
        if metodo == "pix_manual":
            # Mesmo prazo da tela: Pix gerado vale 30 minutos.
            pagamento = {"payment_method": "pix",
                         "pix": {"expires_in": 1800}}
        elif metodo == "boleto_hibrido":
            # Boleto com registro exige address no customer e
            # due_at datetime ISO (nao data pura).
            endereco = dados.get("endereco") or {}
            cliente["address"] = {
                "line_1": ", ".join(
                    parte for parte in (
                        endereco.get("number"),
                        endereco.get("street"),
                        endereco.get("locality")) if parte),
                "zip_code": endereco.get("postal_code", ""),
                "city": endereco.get("city", ""),
                "state": endereco.get("region_code", ""),
                "country": "BR"}
            pagamento = {"payment_method": "boleto",
                         "boleto": {
                             "due_at": _fim_do_dia_utc(
                                 dados["vencimento"])}}
        else:
            _recusa("pagarme", metodo)
        pedido = self.chamar("POST", "/orders", {
            "code": referencia, "customer": cliente,
            "metadata": {"referencia": referencia},
            "items": [{"amount": centavos(valor), "description":
                       "Mensalidade", "quantity": 1}],
            "payments": [pagamento]})
        resultado = {"provedor_id": pedido.get("id", "")}
        for cobranca in pedido.get("charges", []) or []:
            resultado["provedor_id_secundario"] = \
                cobranca.get("id", "")
            transacao = cobranca.get("last_transaction") or {}
            qr = transacao.get("qr_code", "")
            # No boleto qr_code e URL da imagem, nao copia-e-cola.
            resultado["qr_code"] = "" if qr.startswith("http") else qr
            resultado["boleto_url"] = (
                transacao.get("pdf") or transacao.get("url") or "")
            resultado["linha_digitavel"] = transacao.get("line", "")
        return resultado


class StripeCliente:
    """Stripe Connect: plataforma cobra na conta da academia."""

    # payment_method_types na criacao saiu na API
    # 2026-09-30.endive: fixa a versao e usa
    # allowed_payment_method_types, conferindo a resposta.
    VERSAO_API = "2026-09-30.endive"

    def __init__(self, conta_conectada="", token_academia="",
                 transporte=None):
        self.conta = conta_conectada
        self.chave = (settings.STRIPE_PLATFORM_SECRET_KEY
                      or token_academia)
        self._transporte = transporte or requests.post
        self._transporte_get = transporte
        self._transporte_delete = transporte

    def _cabecalhos(self):
        cabecalhos = {"Authorization": f"Bearer {self.chave}",
                      "Stripe-Version": self.VERSAO_API}
        if self.conta:
            cabecalhos["Stripe-Account"] = self.conta
        return cabecalhos

    def _post(self, caminho, dados):
        try:
            resposta = self._transporte(
                f"https://api.stripe.com{caminho}", data=dados,
                headers=self._cabecalhos(), timeout=20)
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
        # Contrato documentado: GET /v1/accounts/{acct} com a
        # chave da plataforma; sem conta conectada, a chave da
        # propria academia le a conta dela em /v1/account.
        caminho = (f"/v1/accounts/{self.conta}" if self.conta
                   else "/v1/account")
        try:
            resposta = (self._transporte_get or requests.get)(
                f"https://api.stripe.com{caminho}",
                headers=self._cabecalhos(), timeout=20)
        except Exception:
            raise ErroDominio(
                "Não foi possível falar com a Stripe agora.",
                status=502)
        if resposta.status_code >= 400:
            raise ErroDominio(
                "A Stripe recusou a conexão da academia "
                f"(erro {resposta.status_code}).", status=502)
        return resposta.json()

    def cancelar_pagamento(self, sessao_id, valor=None):
        # Expirar a sessao aberta cancela a compra pendente.
        return self._post(
            f"/v1/checkout/sessions/{sessao_id}/expire", {})

    def cancelar_assinatura(self, assinatura_id):
        try:
            resposta = (self._transporte_delete
                        or requests.delete)(
                f"https://api.stripe.com/v1/subscriptions/"
                f"{assinatura_id}",
                headers=self._cabecalhos(), timeout=20)
        except Exception:
            raise ErroDominio(
                "Não foi possível falar com a Stripe agora.",
                status=502)
        if resposta.status_code >= 400:
            raise ErroDominio(
                "A Stripe recusou o cancelamento "
                f"(erro {resposta.status_code}).", status=502)
        return resposta.json()

    def cobrar(self, metodo, aluno, valor, referencia, dados):
        metodos = {"pix_manual": "pix", "boleto_hibrido": "boleto",
                   "cartao_recorrente": "card"}.get(metodo)
        if metodos is None:
            _recusa("stripe", metodo)
        base = (getattr(settings, "ERP_BASE_URL", "") or "").rstrip("/")
        if not base.startswith("https://"):
            raise ErroDominio(
                "Stripe aguarda o endereço público HTTPS do "
                "sistema configurado no servidor.", status=503)
        corpo = {
            "mode": "subscription" if metodo == "cartao_recorrente"
                    else "payment",
            "success_url": f"{base}/pagamento/{aluno['cod_aluno']}/metodos/?sessao={{CHECKOUT_SESSION_ID}}",
            "cancel_url": f"{base}/pagamento/{aluno['cod_aluno']}/metodos/",
            "customer_email": aluno["email"],
            "allowed_payment_method_types[0]": metodos,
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
        if metodo == "pix_manual":
            # Mesmo prazo da tela: Pix gerado vale 30 minutos
            # (minimo aceito para expires_at da sessao).
            import time
            corpo["expires_at"] = int(time.time()) + 1800
        sessao = self._post("/v1/checkout/sessions", corpo)
        disponiveis = sessao.get("payment_method_types") or []
        if disponiveis and metodos not in disponiveis:
            # allowed_ filtra incompatível em silencio: sem o
            # metodo na resposta, recusa honesta em vez de
            # mandar o aluno para um checkout sem Pix/boleto.
            raise ErroDominio(
                "A Stripe não liberou esse método para a conta "
                "da academia. Fale com a administração.",
                status=403)
        return {"provedor_id": sessao.get("id", ""),
                "assinatura_id": sessao.get("subscription") or "",
                "url": sessao.get("url", "")}


def cliente_para(config, token, transporte=None):
    gateway = config.gateway if config else "mercadopago"
    # Servidor decide (ERP_AMBIENTE): producao -> producao,
    # staging/desenvolvimento/teste -> sandbox. Campo
    # Ambiente nao existe mais no admin.
    from .gateway import ambiente_gateway
    ambiente = ambiente_gateway()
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
