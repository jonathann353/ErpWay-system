"""Vínculo de dispositivo e step-up (Pacote 7).

Primeiro acesso (login ou aceite de convite) vincula a sessão ao
aparelho por três sinais minimizados: identificador aleatório em
cookie HttpOnly, fingerprint grosseiro (família do navegador,
sistema e idioma) e rede aproximada. Só hashes HMAC são guardados;
User-Agent bruto, IP preciso e token nunca são persistidos nem
logados. Troca de rede sozinha (IP móvel) não barra. Outro
aparelho, ou fingerprint incompatível, exige step-up: 2FA para o
dono, senha para os demais papéis. Reuso de cookie de geração
antiga após rotação revoga a família inteira.

Antes da migration 0016, o mesmo contrato roda sobre sessão +
cache compartilhado (Redis em produção); sem Redis degrada por
processo, sem quebrar tela nem fingir persistência.
"""

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.utils import timezone

from ...models_plataforma import DispositivoConfiavel
from . import schema

logger = logging.getLogger(__name__)

COOKIE = "erp_dispositivo"
TABELA = "plataforma_dispositivo_confiavel"
PAPEIS = ("admin", "instrutor", "aluno", "dono_plataforma")
_disponivel_cache = {}


def alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def disponivel():
    chave = alias()
    guardado = _disponivel_cache.get(chave)
    if guardado is not None:
        valor, expira_em = guardado
        if valor or time.monotonic() < expira_em:
            return valor
    try:
        estado = schema.estado_tabelas(chave, (TABELA,))
    except Exception:
        return False
    valor = estado == schema.DISPONIVEL
    _disponivel_cache[chave] = (
        valor, time.monotonic() + (0 if valor else 5))
    return valor


def _hash(valor):
    return hmac.new(
        settings.SECRET_KEY.encode(), str(valor).encode(),
        hashlib.sha256).hexdigest()


def _familia_navegador(ua):
    ua = ua.lower()
    for nome, marcas in (
            ("Edge", ("edg/",)), ("Opera", ("opr/",)),
            ("Chrome", ("chrome/", "crios/")),
            ("Firefox", ("firefox/", "fxios/")),
            ("Safari", ("safari/",))):
        if any(marca in ua for marca in marcas):
            return nome
    return "Navegador"


def _familia_sistema(ua):
    ua = ua.lower()
    for nome, marcas in (
            ("Android", ("android",)),
            ("iPhone/iPad", ("iphone", "ipad", "ios")),
            ("Windows", ("windows",)),
            ("macOS", ("macintosh", "mac os")),
            ("Linux", ("linux",))):
        if any(marca in ua for marca in marcas):
            return nome
    return "Sistema"


def sinais(request):
    """Sinais minimizados do pedido; nada bruto sai daqui."""
    ua = request.headers.get("User-Agent", "")[:512]
    navegador = _familia_navegador(ua)
    sistema = _familia_sistema(ua)
    idioma = re.split(
        r"[,;]", request.headers.get("Accept-Language", ""))[0]
    idioma = idioma.strip().lower()[:12] or "indefinido"
    plataforma = request.headers.get("Sec-CH-UA-Platform", "")
    plataforma = re.sub(r"[^A-Za-z ]", "", plataforma)[:30].strip()
    fingerprint = "|".join(
        (navegador, sistema, idioma, plataforma.lower()))
    token = request.COOKIES.get(COOKIE, "")
    token_valido = bool(re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token))
    return {
        "fingerprint_hash": _hash("fp:" + fingerprint),
        "rede_hash": _hash("rede:" + _rede_aproximada(request)),
        "dispositivo_hash": _hash("disp:" + token)
        if token_valido else "",
        "rotulo": f"{navegador} em {sistema}"[:80],
    }


def _rede_aproximada(request):
    bruto = request.headers.get("X-Forwarded-For", "")
    candidatos = [parte.strip() for parte in bruto.split(",")]
    candidatos.append(request.META.get("REMOTE_ADDR", ""))
    for candidato in candidatos:
        try:
            ip = ipaddress.ip_address(candidato)
        except ValueError:
            continue
        rede = ipaddress.ip_network(
            f"{ip}/{24 if ip.version == 4 else 48}", strict=False)
        return str(rede.network_address)
    return "desconhecida"


def _expira():
    dias = max(1, int(getattr(
        settings, "ERP_RETENCAO_DISPOSITIVOS_DIAS", 180)))
    return timezone.now() + timedelta(days=dias)


def _chave_cache(familia_hash):
    return f"dispositivo-familia:{familia_hash}"


def _registro_cache(familia_hash):
    try:
        return cache.get(_chave_cache(familia_hash))
    except Exception:
        return None


def _gravar_cache(familia_hash, dados):
    try:
        cache.set(_chave_cache(familia_hash), dados,
                  timeout=180 * 24 * 60 * 60)
    except Exception:
        logger.warning("Cache de dispositivo indisponível")


def _dados_sessao(request):
    sessao = request.session
    return {
        "familia_hash": sessao.get("dispositivo_familia") or "",
        "geracao": int(sessao.get("dispositivo_geracao") or 0),
        "dispositivo_hash": sessao.get("dispositivo_hash") or "",
        "fingerprint_hash": sessao.get("dispositivo_fingerprint") or "",
        "rede_hash": sessao.get("dispositivo_rede") or "",
        "rotulo": sessao.get("dispositivo_rotulo") or "",
        "revogado": bool(sessao.get("dispositivo_revogado")),
    }


def _por_sessao(request, dados):
    sessao = request.session
    sessao["dispositivo_familia"] = dados["familia_hash"]
    sessao["dispositivo_geracao"] = dados["geracao"]
    sessao["dispositivo_hash"] = dados["dispositivo_hash"]
    sessao["dispositivo_fingerprint"] = dados["fingerprint_hash"]
    sessao["dispositivo_rede"] = dados.get("rede_hash", "")
    sessao["dispositivo_rotulo"] = dados.get("rotulo", "")
    sessao.pop("dispositivo_pendente", None)
    sessao.pop("dispositivo_revogado", None)


def _persistir(request, dados, step_up=False):
    """Grava no banco quando há tabela; sempre espelha no cache."""
    agora = timezone.now()
    if step_up:
        dados["ultimo_step_up_em"] = agora.isoformat()
    _gravar_cache(dados["familia_hash"], dados)
    if not disponivel():
        return
    try:
        DispositivoConfiavel.objects.using(alias()).update_or_create(
            familia_hash=dados["familia_hash"],
            defaults={
                "usuario_id": request.session.get("user_id"),
                "academia_id": request.session.get("academia_id"),
                "papel": request.session.get("papel") or "",
                "geracao": dados["geracao"],
                "dispositivo_hash": dados["dispositivo_hash"],
                "fingerprint_hash": dados["fingerprint_hash"],
                "rede_hash": dados.get("rede_hash", ""),
                "rotulo": dados.get("rotulo", ""),
                "ultimo_step_up_em": agora if step_up else None,
                "revogado_em": agora if dados.get("revogado") else None,
                "expira_em": _expira(),
            })
    except DatabaseError:
        logger.warning(
            "Dispositivo não persistido; seguindo por sessão/cache")


def _carregar(request, familia_hash):
    if disponivel():
        try:
            registro = (DispositivoConfiavel.objects.using(alias())
                        .filter(familia_hash=familia_hash).first())
        except DatabaseError:
            registro = None
        if registro is not None:
            if registro.expira_em <= timezone.now():
                return {"revogado": True, "geracao": registro.geracao}
            return {
                "familia_hash": registro.familia_hash,
                "geracao": registro.geracao,
                "dispositivo_hash": registro.dispositivo_hash,
                "fingerprint_hash": registro.fingerprint_hash,
                "rede_hash": registro.rede_hash,
                "rotulo": registro.rotulo,
                "revogado": registro.revogado_em is not None,
                "usuario_id": registro.usuario_id,
                "papel": registro.papel,
            }
    return _registro_cache(familia_hash)


def vincular_primeiro_acesso(request, resposta):
    """Liga a sessão recém-autenticada ao aparelho atual."""
    papel = request.session.get("papel")
    if papel not in PAPEIS or not request.session.get("user_id"):
        return resposta
    token = secrets.token_urlsafe(32)
    atuais = sinais(request)
    dados = {
        "familia_hash": _hash("familia:" + secrets.token_urlsafe(32)),
        "geracao": 1,
        "dispositivo_hash": _hash("disp:" + token),
        "fingerprint_hash": atuais["fingerprint_hash"],
        "rede_hash": atuais["rede_hash"],
        "rotulo": atuais["rotulo"],
        "revogado": False,
        "usuario_id": request.session.get("user_id"),
        "papel": papel,
    }
    _por_sessao(request, dados)
    request.session["step_up_em"] = int(time.time())
    _persistir(request, dados, step_up=True)
    _definir_cookie(resposta, token)
    return resposta


def _definir_cookie(resposta, token):
    resposta.set_cookie(
        COOKIE, token,
        max_age=max(1, int(getattr(
            settings, "ERP_RETENCAO_DISPOSITIVOS_DIAS", 180)))
        * 24 * 60 * 60,
        httponly=True, samesite="Lax",
        secure=bool(getattr(settings, "SESSION_COOKIE_SECURE", False)),
        path="/")


def avaliar(request):
    """'ok', 'step_up' ou 'revogado' para a sessão atual."""
    papel = request.session.get("papel")
    if papel not in PAPEIS or not request.session.get("user_id"):
        return "ok"
    sessao = _dados_sessao(request)
    if not sessao["familia_hash"]:
        # Sessão anterior ao Pacote 7: não vincula no escuro um
        # cookie possivelmente roubado; confirma uma vez.
        return "step_up"
    registro = _carregar(request, sessao["familia_hash"])
    if registro is None:
        # Sem banco/cache (pré-0016 e processo novo), a sessão
        # assinada ainda prova o vínculo original; compara os
        # sinais guardados nela.
        registro = sessao
    if registro.get("revogado"):
        return "revogado"
    if int(registro.get("geracao") or 0) > sessao["geracao"]:
        # Cookie de geração antiga reapareceu após rotação:
        # mata a família inteira, inclusive a sessão atual.
        registro = dict(registro)
        registro["revogado"] = True
        _gravar_cache(sessao["familia_hash"], registro)
        if disponivel():
            try:
                DispositivoConfiavel.objects.using(alias()).filter(
                    familia_hash=sessao["familia_hash"]).update(
                        revogado_em=timezone.now())
            except DatabaseError:
                pass
        return "revogado"
    if registro.get("usuario_id") not in (
            None, request.session.get("user_id")):
        return "revogado"
    atuais = sinais(request)
    mesmo_aparelho = bool(
        atuais["dispositivo_hash"]
        and hmac.compare_digest(
            atuais["dispositivo_hash"],
            registro.get("dispositivo_hash") or ""))
    mesmo_fingerprint = hmac.compare_digest(
        atuais["fingerprint_hash"],
        registro.get("fingerprint_hash") or "")
    if mesmo_aparelho and mesmo_fingerprint:
        # Rede aproximada diferente sozinha nunca barra (móvel);
        # só atualiza o sinal minimizado.
        if atuais["rede_hash"] != registro.get("rede_hash"):
            registro = dict(registro)
            registro["rede_hash"] = atuais["rede_hash"]
            _gravar_cache(sessao["familia_hash"], registro)
            request.session["dispositivo_rede"] = atuais["rede_hash"]
        return "ok"
    return "step_up"


def confirmar_step_up(request, resposta):
    """Após prova válida: gira sessão/geração e troca o vínculo."""
    sessao = _dados_sessao(request)
    familia = sessao["familia_hash"] or _hash(
        "familia:" + secrets.token_urlsafe(32))
    token = secrets.token_urlsafe(32)
    atuais = sinais(request)
    dados = {
        "familia_hash": familia,
        "geracao": sessao["geracao"] + 1,
        "dispositivo_hash": _hash("disp:" + token),
        "fingerprint_hash": atuais["fingerprint_hash"],
        "rede_hash": atuais["rede_hash"],
        "rotulo": atuais["rotulo"],
        "revogado": False,
        "usuario_id": request.session.get("user_id"),
        "papel": request.session.get("papel"),
    }
    # cycle_key preserva os dados e invalida a chave anterior no
    # backend de banco; a geração invalida cópias assinadas.
    try:
        request.session.cycle_key()
    except Exception:
        pass
    _por_sessao(request, dados)
    request.session["step_up_em"] = int(time.time())
    _persistir(request, dados, step_up=True)
    _definir_cookie(resposta, token)
    enviar_aviso_novo_dispositivo(request, atuais["rotulo"])
    return resposta


def step_up_recente(request):
    try:
        quando = int(request.session.get("step_up_em") or 0)
    except (TypeError, ValueError):
        return False
    janela = max(60, int(getattr(
        settings, "ERP_STEP_UP_JANELA_SEGUNDOS", 15 * 60)))
    return 0 <= int(time.time()) - quando <= janela


def enviar_aviso_novo_dispositivo(request, rotulo):
    """Aviso por e-mail sem código, token, IP ou fingerprint."""
    try:
        from django.contrib.auth import get_user_model
        usuario = (get_user_model().objects.using(alias())
                   .filter(pk=request.session.get("user_id")).first())
        email = getattr(usuario, "email", "") or ""
        if not email:
            return False
        from . import imagens
        assunto = "Novo dispositivo confirmado na sua conta"
        texto = (
            "Um novo dispositivo foi confirmado na sua conta do "
            f"sistema ({rotulo}). Se não foi você, troque sua senha "
            "imediatamente e avise a administração.")
        remetente = getattr(settings, "DEFAULT_FROM_EMAIL", "")
        if not remetente:
            return False
        return bool(imagens.enviar_email(
            assunto, texto, remetente, [email],
            fail_silently=True,
            academia_id=request.session.get("academia_id")))
    except Exception:
        logger.exception("Aviso de novo dispositivo não enviado")
        return False
