"""Autenticacao e separacao de papeis: academia x dono da plataforma.

O dono da plataforma e um papel proprio (``dono_plataforma``), fora
dos papeis de academia (admin, recepcao, instrutor, aluno). Nem
``is_superuser`` nem ``is_staff`` concedem esse papel: so entra quem
estiver na allowlist de usernames da variavel de ambiente
``ERP_PLATFORM_OWNER_USERNAMES`` (settings.PLATFORM_OWNER_USERNAMES).
Sem allowlist configurada, ninguem entra na area do dono
(fail closed).

A conta do dono e separada da conta de academia: username da
allowlist nao entra pelo login da academia, e conta de academia --
mesmo superusuario -- nao entra pelo login do dono. Quem precisar
dos dois papeis usa duas contas.
"""

import hashlib
import hmac
import logging
import time

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache

from ..core import escritas_orm

from ..core import leituras_orm

logger = logging.getLogger(__name__)

PAPEL_DONO_PLATAFORMA = "dono_plataforma"
PAPEIS_ACADEMIA = ("admin", "recepcao", "instrutor", "aluno")

LOGIN_ERRO_GENERICO = "Usuário ou senha inválidos."
LOGIN_BLOQUEIO = "Muitas tentativas. Aguarde alguns minutos e tente de novo."


def usernames_dono():
    """Usernames autorizados como dono, normalizados (minusculas)."""
    bruto = getattr(settings, "PLATFORM_OWNER_USERNAMES", ()) or ()
    if isinstance(bruto, str):
        bruto = bruto.split(",")
    return {
        str(nome).strip().lower()
        for nome in bruto
        if str(nome).strip()
    }


def allowlist_configurada():
    return bool(usernames_dono())


def eh_dono_plataforma(username):
    """True somente para username presente na allowlist do ambiente."""
    if not username:
        return False
    return str(username).strip().lower() in usernames_dono()


def _supabase():
    from supabase import create_client

    if not settings.SUPABASE_URL or not settings.SUPABASE_SECRET_KEY:
        raise RuntimeError("Supabase nao configurado para auth_user.")
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)


def buscar_usuario(username):
    """Linha de auth_user pelo username, ou dict vazio.

    ORM no alias ``erp`` quando configurado; senao, o mesmo fallback
    Supabase do login da academia.
    """
    return leituras_orm.usuario_por_username(
        username,
        lambda: (_supabase().table("auth_user").select("*")
                 .eq("username", username).execute().data or [{}])[0] or {})


def criar_usuario(dados):
    """Cria auth_user pelo ORM/fallback existente; retorna o id."""
    return escritas_orm.criar_usuario(
        dados,
        lambda dados_supabase: _supabase().table("auth_user")
        .insert(dados_supabase).execute())


def conta_ativa(usuario):
    """So um falso explicito desativa; null legado nao tranca a conta."""
    valor = (usuario or {}).get("is_active")
    if valor is None:
        return True
    if isinstance(valor, str):
        return valor.strip().lower() not in ("false", "f", "0", "nao", "não")
    return bool(valor)


def senha_confere_e_migra(usuario, password):
    """Confere hash forte ou SHA-256 legado, migrando o legado.

    Mesma regra do login da academia: hash antigo de 64 hex confere
    em tempo constante e e substituido por hash forte na hora.
    """
    armazenado = (usuario or {}).get("password") or ""
    if not armazenado or not password:
        return False
    if check_password(password, armazenado):
        return True
    if len(armazenado) == 64 and hmac.compare_digest(
            hashlib.sha256(password.encode()).hexdigest(), armazenado):
        novo_hash = make_password(password)
        try:
            escritas_orm.atualizar_senha_usuario(
                usuario["id"], novo_hash,
                lambda: _supabase().table("auth_user").update(
                    {"password": novo_hash}).eq("id", usuario["id"]).execute())
        except Exception as erro:  # migracao nao pode trancar o login
            logger.warning(
                "Migracao de hash legado falhou (%s)", type(erro).__name__)
        return True
    return False


# --- Trava de forca bruta distribuida (M03) ---------------------
# Quatro contadores no cache compartilhado (Redis em staging/
# producao, obrigatorio no boot; locmem so degrada em dev/teste e
# registra aviso): par conta+IP (teto duro), conta em qualquer IP
# (spraying distribuido), IP em qualquer conta e global. Conta/IP/
# global nao trancam para sempre: passado o teto, vale atraso
# progressivo desde a ultima falha (teto de 60s), entao a vitima em
# IP compartilhado entra com a senha certa depois da espera e o
# sucesso limpa par+conta. Chaves com hash: username/IP nao vao crus
# ao cache.

_aviso_cache_local = False


def _avisar_cache_local():
    global _aviso_cache_local
    if not getattr(settings, "CACHE_COMPARTILHADO", False) \
            and not _aviso_cache_local:
        _aviso_cache_local = True
        logger.warning(
            "Rate limit de login em cache por processo "
            "(REDIS_URL ausente): vale so neste worker")


def ip_cliente(request):
    """IP real do cliente para rate limit (S07).

    Sem trust de proxy, so REMOTE_ADDR. Com trust, o cliente e a
    entrada do X-Forwarded-For anterior aos proxies confiaveis;
    entradas forjadas a esquerda sao ignoradas.
    """
    meta = getattr(request, "META", {}) or {}
    remoto = str(meta.get("REMOTE_ADDR") or "sem-ip")
    if not getattr(settings, "TRUST_PROXY_HEADERS", False):
        return remoto
    partes = [p.strip() for p in
              str(meta.get("HTTP_X_FORWARDED_FOR") or "").split(",")
              if p.strip()]
    if not partes:
        return remoto
    saltos = max(0, int(getattr(settings, "PROXIES_CONFIAVEIS", 1)))
    indice = len(partes) - 1 - saltos
    if indice < 0:
        indice = 0
    candidato = partes[indice]
    import ipaddress
    try:
        return str(ipaddress.ip_address(candidato))
    except ValueError:
        return remoto


def _ip_texto(ip_ou_request):
    if hasattr(ip_ou_request, "META"):
        return ip_cliente(ip_ou_request)
    return str(ip_ou_request or "sem-ip")


def _chave_escopo(escopo, area, username, ip):
    if escopo == "par":
        bruto = f"{area}|par|{username}|{ip}"
    elif escopo == "conta":
        bruto = f"{area}|conta|{username}"
    elif escopo == "ip":
        bruto = f"{area}|ip|{ip}"
    else:
        bruto = f"{area}|global"
    return "login-tentativas:" + hashlib.sha256(
        bruto.encode()).hexdigest()


def _chave_tentativas(ip_ou_request, username, area):
    return _chave_escopo(
        "par", area, str(username or "").strip().lower(),
        _ip_texto(ip_ou_request))


def _limites():
    return {
        "par": max(1, settings.LOGIN_MAX_TENTATIVAS),
        "conta": max(1, getattr(
            settings, "LOGIN_MAX_TENTATIVAS_CONTA", 20)),
        "ip": max(1, getattr(
            settings, "LOGIN_MAX_TENTATIVAS_IP", 50)),
        "global": max(1, getattr(
            settings, "LOGIN_MAX_TENTATIVAS_GLOBAL", 500)),
    }


def _contadores(ip, username, area):
    usuario = str(username or "").strip().lower()
    ip = _ip_texto(ip)
    return {
        escopo: cache.get(
            _chave_escopo(escopo, area, usuario, ip), 0) or 0
        for escopo in ("par", "conta", "ip", "global")}


def _espera_escopo(escopo, contagem, limite, ip, username, area):
    if contagem < limite:
        return 0
    chave = _chave_escopo(
        escopo, area, str(username or "").strip().lower(),
        _ip_texto(ip)) + ":ultima"
    ultima = cache.get(chave)
    if not ultima:
        return 0
    excesso = contagem - limite
    atraso = min(60, 2 ** min(excesso, 6))
    restante = atraso - (time.time() - float(ultima))
    return max(0, int(restante + 0.999)) if restante > 0 else 0


def login_espera_segundos(ip, username, area="dono"):
    """Segundos de atraso progressivo restantes (0 = pode tentar).

    O par conta+IP no teto bloqueia pela janela inteira (devolve a
    janela); conta/IP/global devolvem so o atraso progressivo.
    """
    _avisar_cache_local()
    contadores = _contadores(ip, username, area)
    limites = _limites()
    if contadores["par"] >= limites["par"]:
        return max(60, settings.LOGIN_JANELA_SEGUNDOS)
    return max(
        _espera_escopo(escopo, contadores[escopo], limites[escopo],
                       ip, username, area)
        for escopo in ("conta", "ip", "global"))


def login_bloqueado(ip, username, area="dono"):
    return login_espera_segundos(ip, username, area) > 0


def _incrementar(chave, janela):
    try:
        cache.add(chave, 0, timeout=janela)
        cache.incr(chave)
    except ValueError:
        cache.set(chave, 1, timeout=janela)


def login_registrar_falha(ip, username, area="dono"):
    _avisar_cache_local()
    usuario = str(username or "").strip().lower()
    ip = _ip_texto(ip)
    janela = max(60, settings.LOGIN_JANELA_SEGUNDOS)
    agora = time.time()
    for escopo in ("par", "conta", "ip", "global"):
        chave = _chave_escopo(escopo, area, usuario, ip)
        _incrementar(chave, janela)
        cache.set(chave + ":ultima", agora, timeout=janela)


def login_limpar_falhas(ip, username, area="dono"):
    usuario = str(username or "").strip().lower()
    ip = _ip_texto(ip)
    for escopo in ("par", "conta"):
        chave = _chave_escopo(escopo, area, usuario, ip)
        cache.delete(chave)
        cache.delete(chave + ":ultima")
