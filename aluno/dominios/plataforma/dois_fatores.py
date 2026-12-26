"""Dois fatores (TOTP) da conta do dono da plataforma (B07).

Sem dependencia de servico externo: TOTP RFC 6238 com janela de
um passo para cada lado, segredo guardado cifrado com chave do
ambiente (``ERP_2FA_ENCRYPTION_KEY``) e codigos de recuperacao
de uso unico guardados somente como hash. Sem a chave no
ambiente, a ativacao e recusada com motivo honesto -- segredo
nunca nasce em texto puro no banco nem no codigo.

A cifra e fluxo HMAC-SHA256 (contador) com etiqueta de
autenticidade HMAC sobre nonce+cifrado, chave derivada por
SHA-256 da variavel de ambiente. Trocar a chave invalida os
segredos guardados: o dono desativa com codigo de recuperacao
antes de trocar, ou o registro e removido manualmente no banco
(recuperacao documentada, sem bypass silencioso na aplicacao).
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password

PASSO_SEGUNDOS = 30
JANELA_PASSOS = 1
QTD_CODIGOS_RECUPERACAO = 8


def chave_configurada():
    return bool(
        (getattr(settings, "ERP_2FA_ENCRYPTION_KEY", "") or "").strip())


def _chave():
    bruto = (getattr(settings, "ERP_2FA_ENCRYPTION_KEY", "")
             or "").strip()
    if not bruto:
        raise ValueError("ERP_2FA_ENCRYPTION_KEY nao configurada")
    return hashlib.sha256(bruto.encode()).digest()


def gerar_segredo():
    """Segredo TOTP base32 de 160 bits, para o app autenticador."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _fluxo(chave, nonce, tamanho):
    saida = b""
    contador = 0
    while len(saida) < tamanho:
        saida += hmac.new(
            chave, nonce + struct.pack(">I", contador),
            hashlib.sha256).digest()
        contador += 1
    return saida[:tamanho]


def cifrar_segredo(segredo):
    chave = _chave()
    nonce = secrets.token_bytes(16)
    claro = segredo.encode()
    fluxo = _fluxo(chave, nonce, len(claro))
    cifrado = bytes(a ^ b for a, b in zip(claro, fluxo))
    etiqueta = hmac.new(
        chave, b"erpway-2fa" + nonce + cifrado,
        hashlib.sha256).digest()
    return base64.urlsafe_b64encode(
        nonce + etiqueta + cifrado).decode()


def decifrar_segredo(guardado):
    chave = _chave()
    bruto = base64.urlsafe_b64decode(str(guardado or "").encode())
    nonce, etiqueta, cifrado = bruto[:16], bruto[16:48], bruto[48:]
    esperada = hmac.new(
        chave, b"erpway-2fa" + nonce + cifrado,
        hashlib.sha256).digest()
    if not hmac.compare_digest(etiqueta, esperada):
        raise ValueError("segredo de dois fatores nao confere")
    fluxo = _fluxo(chave, nonce, len(cifrado))
    return bytes(a ^ b for a, b in zip(cifrado, fluxo)).decode()


def codigo_totp(segredo, quando=None):
    """Codigo de 6 digitos do passo atual (RFC 6238, SHA-1)."""
    passo = int((quando if quando is not None else time.time())
                // PASSO_SEGUNDOS)
    return _codigo_do_passo(segredo, passo)


def _codigo_do_passo(segredo, passo):
    preenchido = segredo.upper()
    preenchido += "=" * (-len(preenchido) % 8)
    chave = base64.b32decode(preenchido)
    resumo = hmac.new(
        chave, struct.pack(">Q", passo), hashlib.sha1).digest()
    deslocamento = resumo[-1] & 0x0F
    numero = struct.unpack(
        ">I", resumo[deslocamento:deslocamento + 4])[0] & 0x7FFFFFFF
    return f"{numero % 1_000_000:06d}"


def passo_do_codigo(segredo, codigo, quando=None):
    """Passo TOTP que o codigo prova, ou None (M04 anti-reuso)."""
    digitado = "".join(
        caractere for caractere in str(codigo or "")
        if caractere.isdigit())
    if len(digitado) != 6 or not segredo:
        return None
    passo = int((quando if quando is not None else time.time())
                // PASSO_SEGUNDOS)
    for delta in range(-JANELA_PASSOS, JANELA_PASSOS + 1):
        if hmac.compare_digest(
                _codigo_do_passo(segredo, passo + delta), digitado):
            return passo + delta
    return None


def codigo_confere(segredo, codigo, quando=None):
    return passo_do_codigo(segredo, codigo, quando) is not None


def url_otpauth(username, segredo):
    rotulo = quote(f"ERP Way Systems:{username}")
    return (
        f"otpauth://totp/{rotulo}?secret={segredo}"
        "&issuer=ERP%20Way%20Systems&algorithm=SHA1&digits=6&period=30")


def qr_svg_data_uri(username, segredo):
    """QR do otpauth como data URI SVG, ou '' se nao der."""
    try:
        import io

        import segno

        buffer = io.BytesIO()
        segno.make(url_otpauth(username, segredo), error="m").save(
            buffer, kind="svg", scale=6, border=2,
            dark="#111827", light="#ffffff")
        return ("data:image/svg+xml;base64,"
                + base64.b64encode(buffer.getvalue()).decode())
    except Exception:
        return ""


def gerar_codigos_recuperacao():
    """Codigos legiveis de uso unico; so o hash vai ao banco."""
    codigos = []
    for _ in range(QTD_CODIGOS_RECUPERACAO):
        bruto = secrets.token_hex(5).upper()
        codigos.append(f"{bruto[:5]}-{bruto[5:]}")
    return codigos


def hash_codigo_recuperacao(codigo):
    return make_password(_normalizar_recuperacao(codigo))


def _normalizar_recuperacao(codigo):
    return "".join(
        caractere for caractere in str(codigo or "").upper()
        if caractere.isalnum())


def consumir_codigo_recuperacao(hashes, codigo):
    """(confere, hashes_restantes) -- uso unico de verdade."""
    digitado = _normalizar_recuperacao(codigo)
    if len(digitado) != 10:
        return False, list(hashes or [])
    restantes = []
    confere = False
    for guardado in hashes or []:
        if not confere and check_password(digitado, guardado):
            confere = True
            continue
        restantes.append(guardado)
    return confere, restantes
