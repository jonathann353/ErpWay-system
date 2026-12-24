"""Diagnostico seguro do Mercado Pago: nunca expoe token/documento.

Usado pela view do Pix (log estruturado do erro) e pelo comando
`python manage.py diagnostico_mercadopago`, cuja saida mascarada pode
ser colada no chat sem segredo nenhum.
"""
import re

API_BASE = "https://api.mercadopago.com"


def tipo_credencial(token):
    """TEST- = teste, APP_USR- = producao (ou conta de teste nova)."""
    token = (token or "").strip()
    if not token:
        return "ausente"
    if token.startswith("TEST-"):
        return "teste (TEST-)"
    if token.startswith("APP_USR-"):
        return "producao (APP_USR-)"
    return "formato desconhecido"


def _mascarar(valor):
    valor = str(valor or "")
    if len(valor) <= 4:
        return "***" if valor else ""
    return valor[:2] + "***" + valor[-2:]


def resumir_erro_mp(resposta_sdk):
    """Extrai status/error/message/causes da resposta, sem dado sensivel."""
    resposta_sdk = resposta_sdk or {}
    corpo = resposta_sdk.get("response") or {}
    causas = []
    for causa in corpo.get("cause") or []:
        if isinstance(causa, dict):
            causas.append({
                "code": causa.get("code"),
                "description": str(causa.get("description") or "")[:200],
            })
        else:
            causas.append({"code": None, "description": str(causa)[:200]})
    return {
        "http_status": resposta_sdk.get("status"),
        "error": corpo.get("error"),
        "message": str(corpo.get("message") or "")[:200],
        "causes": causas,
    }


def cpf_valido(documento):
    d = re.sub(r"\D", "", documento or "")
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for pos in (9, 10):
        soma = sum(int(d[i]) * (pos + 1 - i) for i in range(pos))
        digito = (soma * 10) % 11
        if digito == 10:
            digito = 0
        if digito != int(d[pos]):
            return False
    return True


def _get(http_get, token, caminho):
    resp = http_get(API_BASE + caminho,
                    headers={"Authorization": "Bearer " + token},
                    timeout=(3.05, 12))
    try:
        corpo = resp.json()
    except Exception:
        corpo = {}
    return resp.status_code, corpo


def diagnosticar_conta(token, http_get=None):
    """Consultas somente leitura: /users/me e /v1/payment_methods.

    Nao cria pagamento. Retorna dict mascarado, seguro para colar.
    """
    if http_get is None:
        import requests
        http_get = requests.get
    token = (token or "").strip()
    resultado = {"credencial": tipo_credencial(token)}
    if not token:
        resultado["erro"] = "MERCADO_PAGO_ACCESS_TOKEN vazio no .env"
        return resultado
    try:
        status, me = _get(http_get, token, "/users/me")
    except Exception as exc:  # rede/timeout, sem segredo na mensagem
        resultado["users_me"] = {"erro_rede": type(exc).__name__}
        return resultado
    resultado["users_me"] = {
        "http_status": status,
        "id_mascarado": _mascarar(me.get("id")),
        "site_id": me.get("site_id"),
        "country_id": me.get("country_id"),
        "user_type": me.get("user_type"),
        "error": me.get("error"),
        "message": str(me.get("message") or "")[:200] or None,
    }
    try:
        status, metodos = _get(http_get, token, "/v1/payment_methods")
    except Exception as exc:
        resultado["payment_methods"] = {"erro_rede": type(exc).__name__}
        return resultado
    pix = None
    if isinstance(metodos, list):
        for metodo in metodos:
            if isinstance(metodo, dict) and metodo.get("id") == "pix":
                pix = {"id": "pix", "status": metodo.get("status"),
                       "payment_type_id": metodo.get("payment_type_id")}
                break
    resultado["payment_methods"] = {
        "http_status": status,
        "total": len(metodos) if isinstance(metodos, list) else None,
        "pix": pix,
        "error": metodos.get("error") if isinstance(metodos, dict) else None,
    }
    # Leitura do diagnostico, sem inventar: so o que as respostas provam.
    if resultado["users_me"]["http_status"] != 200:
        resultado["conclusao"] = ("Token recusado pelo Mercado Pago: confira se o "
                                  "Access Token foi copiado inteiro, da aplicacao "
                                  "certa, sem espacos.")
    elif pix is None:
        resultado["conclusao"] = ("Pix nao aparece nos meios de pagamento desta "
                                  "conta/credencial: provavel conta sem chave Pix "
                                  "cadastrada/ativa ou credencial de outra conta.")
    elif pix.get("status") != "active":
        resultado["conclusao"] = ("Pix existe mas nao esta ativo para esta "
                                  "conta/credencial.")
    elif resultado["credencial"].startswith("teste"):
        resultado["conclusao"] = ("Credencial de teste: Pix real nao e gerado; "
                                  "use Credenciais de producao (APP_USR-) da conta "
                                  "recebedora.")
    else:
        resultado["conclusao"] = ("Conta e Pix ativos nas consultas. Se criar Pix "
                                  "ainda recusar, cole o log estruturado "
                                  "'Mercado Pago nao criou o Pix' do servidor.")
    return resultado
