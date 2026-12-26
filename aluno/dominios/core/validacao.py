"""Validação estrita de entrada da API (M14).

JSON precisa ser objeto, números precisam ser finitos e dentro de
tetos sãos, booleanos não viram inteiro e texto tem tamanho máximo.
As funções levantam ValueError com mensagem segura para a tela.
"""

import json
import math
from decimal import Decimal, InvalidOperation

MAX_CORPO_JSON = 256 * 1024


def corpo_json_objeto(request):
    corpo = request.body or b""
    if len(corpo) > MAX_CORPO_JSON:
        raise ValueError("Dados enviados são grandes demais.")
    try:
        dados = json.loads(corpo)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Dados inválidos.")
    if not isinstance(dados, dict):
        raise ValueError("Dados inválidos: esperado um objeto.")
    return dados


def inteiro(valor, campo, minimo=None, maximo=None):
    if isinstance(valor, bool) or valor is None:
        raise ValueError(f"{campo} inválido.")
    if isinstance(valor, float):
        if not math.isfinite(valor) or not valor.is_integer():
            raise ValueError(f"{campo} inválido.")
        valor = int(valor)
    try:
        numero = int(str(valor).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{campo} inválido.")
    if minimo is not None and numero < minimo:
        raise ValueError(f"{campo} inválido.")
    if maximo is not None and numero > maximo:
        raise ValueError(f"{campo} inválido.")
    return numero


def numero_finito(valor, campo, minimo=None, maximo=None,
                  minimo_exclusivo=False):
    if isinstance(valor, bool) or valor is None:
        raise ValueError(f"{campo} inválido.")
    try:
        numero = float(str(valor).strip().replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"{campo} inválido.")
    if not math.isfinite(numero):
        raise ValueError(f"{campo} inválido.")
    if minimo is not None:
        if minimo_exclusivo and numero <= minimo:
            raise ValueError(f"{campo} inválido.")
        if not minimo_exclusivo and numero < minimo:
            raise ValueError(f"{campo} inválido.")
    if maximo is not None and numero > maximo:
        raise ValueError(f"{campo} inválido.")
    return numero


def dinheiro(valor, campo, minimo="0", maximo="1000000",
             minimo_exclusivo=False):
    if isinstance(valor, bool) or valor is None:
        raise ValueError(f"{campo} inválido.")
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{campo} inválido.")
    if not numero.is_finite():
        raise ValueError(f"{campo} inválido.")
    if minimo_exclusivo and numero <= Decimal(minimo):
        raise ValueError(f"{campo} inválido.")
    if not minimo_exclusivo and numero < Decimal(minimo):
        raise ValueError(f"{campo} inválido.")
    if numero > Decimal(maximo):
        raise ValueError(f"{campo} inválido.")
    return numero


def texto(valor, campo, maximo, obrigatorio=False):
    if valor is None:
        valor = ""
    if not isinstance(valor, str):
        raise ValueError(f"{campo} inválido.")
    valor = valor.strip()
    if obrigatorio and not valor:
        raise ValueError(f"{campo} é obrigatório.")
    if len(valor) > maximo:
        raise ValueError(f"{campo} é longo demais.")
    return valor
