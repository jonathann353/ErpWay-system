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


# --- Trava de forca bruta (mesmos limites do login da academia) -----
# Chave com prefixo proprio: falhar no login do dono nao bloqueia o
# login da academia da mesma pessoa, e vice-versa.

def _chave_tentativas(ip_ou_request, username, area):
    # IP explicito (Fase 3); request antigo continua aceito.
    ip = (ip_ou_request.META.get("REMOTE_ADDR")
          if hasattr(ip_ou_request, "META") else ip_ou_request) \
        or "sem-ip"
    bruto = f"{area}|{str(username or '').strip().lower()}|{ip}"
    return "login-tentativas:" + hashlib.sha256(bruto.encode()).hexdigest()


def login_bloqueado(ip, username, area="dono"):
    tentativas = cache.get(_chave_tentativas(ip, username, area), 0)
    return tentativas >= max(1, settings.LOGIN_MAX_TENTATIVAS)


def login_registrar_falha(ip, username, area="dono"):
    chave = _chave_tentativas(ip, username, area)
    janela = max(60, settings.LOGIN_JANELA_SEGUNDOS)
    try:
        cache.incr(chave)
    except ValueError:
        cache.set(chave, 1, timeout=janela)


def login_limpar_falhas(ip, username, area="dono"):
    cache.delete(_chave_tentativas(ip, username, area))
