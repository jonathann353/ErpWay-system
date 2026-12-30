"""Tokens do app: acesso curto + refresh rotativo revogavel.

Sem migration nova: a familia do refresh mora na tabela que ja
existe (plataforma_dispositivo_confiavel, migration 0016), com
papel 'aluno_app'/'instrutor_app'/'admin_app'. So o hash HMAC do identificador da familia e
guardado; o token em si nunca e persistido nem logado.

- Acesso: assinado (SECRET_KEY), 15 minutos, claims minimos.
  Cada pedido confere a familia: logout/revogacao derruba tambem
  o acesso ainda dentro da validade.
- Refresh: assinado, 30 dias, geracao. Cada uso rotaciona a
  geracao; reuso de geracao antiga (token roubado e reusado
  depois da rotacao) revoga a familia inteira.
- Sem a tabela (banco pre-0016): mesmo contrato sobre o cache
  compartilhado (Redis em producao), sem fingir persistencia.
"""

import hashlib
import hmac
import logging
import secrets
import time
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import DatabaseError, connections
from django.utils import timezone

from ...models_plataforma import DispositivoConfiavel
from ..core import schema

logger = logging.getLogger(__name__)


class ErroTransitorio(Exception):
    """Banco indisponivel agora; a sessao NAO esta expirada.

    Conexao ociosa derrubada pelo pooler (Supabase) depois de um
    tempo sem uso nao pode virar 401: o app apagava os tokens e
    deslogava o aluno, e o relogin caia no mesmo erro. Quem
    chama responde 503 e o app mantem a sessao e tenta de novo.
    """


PAPEL_APP = "aluno_app"
PAPEIS_APP = ("aluno_app", "instrutor_app", "admin_app")
TABELA = "plataforma_dispositivo_confiavel"
_SALT = "waygym-app-v1"
_disponivel_cache = {}


def acesso_ttl():
    return int(getattr(
        settings, "ERP_APP_ACCESS_TTL_SEGUNDOS", 15 * 60))


def refresh_ttl():
    return int(getattr(
        settings, "ERP_APP_REFRESH_TTL_SEGUNDOS", 30 * 24 * 3600))


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def _com_retry(operacao):
    """Retry curto fechando a conexao quebrada (pooler ocioso).

    So para operacoes idempotentes ou com trava de geracao
    (update condicional): repetir nao duplica efeito. Erro que
    persiste vira ErroTransitorio, nunca sessao invalida.
    """
    ultimo = None
    for tentativa in range(3):
        try:
            return operacao()
        except DatabaseError as erro:
            ultimo = erro
            try:
                connections[_alias()].close()
            except Exception:
                pass
            if tentativa < 2:
                time.sleep(0.1 * (tentativa + 1))
    raise ErroTransitorio(str(ultimo)) from ultimo


def _tabela_disponivel():
    chave = _alias()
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


def _chave_cache(familia_hash):
    return f"app-familia:{familia_hash}"


def _criar_registro(familia_id, user_id, academia_id, rotulo,
                    papel_app=PAPEL_APP):
    familia_hash = _hash("app-familia:" + familia_id)
    expira_em = timezone.now() + timedelta(seconds=refresh_ttl())
    if _tabela_disponivel():
        try:
            # familia_hash e unico: se a primeira tentativa gravou
            # e a resposta se perdeu, a repeticao nao duplica.
            _com_retry(lambda: DispositivoConfiavel.objects.using(
                _alias()).get_or_create(
                    familia_hash=familia_hash,
                    defaults={
                        "usuario_id": user_id,
                        "academia_id": academia_id or None,
                        "papel": papel_app,
                        "geracao": 1,
                        "dispositivo_hash": _hash(
                            "app-disp:" + familia_id),
                        "fingerprint_hash": _hash("app"),
                        "rede_hash": "",
                        "rotulo": (rotulo or "Aplicativo WayGym")[:80],
                        "expira_em": expira_em,
                    }))
            return
        except ErroTransitorio:
            logger.exception(
                "Familia do app nao gravou no banco; usando cache")
    cache.set(_chave_cache(familia_hash), {
        "user_id": user_id, "academia_id": academia_id,
        "papel_app": papel_app,
        "geracao": 1, "revogado": False,
        "expira_em": expira_em.timestamp(),
    }, timeout=refresh_ttl())


def _ler_registro(familia_id):
    """Dict {user_id, academia_id, geracao, revogado, expira_em}."""
    familia_hash = _hash("app-familia:" + familia_id)
    if _tabela_disponivel():
        # Erro de banco aqui NAO e familia inexistente: sem retry
        # a conexao ociosa derrubada pelo pooler deslogava o aluno
        # depois de um tempo de uso. Persistindo, ErroTransitorio
        # (503 no chamador), nunca 401.
        linha = _com_retry(lambda: (
            DispositivoConfiavel.objects.using(_alias())
            .filter(familia_hash=familia_hash, papel__in=PAPEIS_APP)
            .values("usuario_id", "academia_id", "geracao", "papel",
                    "revogado_em", "expira_em")
            .first()))
        if linha is not None:
            return {
                "user_id": linha["usuario_id"],
                "academia_id": linha["academia_id"],
                "geracao": linha["geracao"],
                "papel_app": linha.get("papel") or PAPEL_APP,
                "revogado": linha["revogado_em"] is not None,
                "expira_em": linha["expira_em"].timestamp(),
            }
    dados = cache.get(_chave_cache(familia_hash))
    return dict(dados) if isinstance(dados, dict) else None


def _gravar_registro(familia_id, dados):
    familia_hash = _hash("app-familia:" + familia_id)
    restante = int(dados["expira_em"] - time.time())
    if restante > 0:
        cache.set(_chave_cache(familia_hash), dados,
                  timeout=restante)


def revogar_familia(familia_id):
    if not familia_id:
        return
    familia_hash = _hash("app-familia:" + str(familia_id))
    if _tabela_disponivel():
        try:
            _com_retry(lambda: DispositivoConfiavel.objects.using(
                _alias()).filter(
                    familia_hash=familia_hash, papel__in=PAPEIS_APP,
                    revogado_em__isnull=True,
                ).update(revogado_em=timezone.now()))
        except ErroTransitorio:
            logger.exception("Revogacao da familia do app falhou")
    dados = cache.get(_chave_cache(familia_hash))
    if isinstance(dados, dict):
        dados["revogado"] = True
        _gravar_registro(str(familia_id), dados)


def familia_valida(familia_id, user_id):
    """Familia existe, e do usuario, nao revogada nem expirada."""
    if not familia_id:
        return False
    registro = _ler_registro(str(familia_id))
    if registro is None or registro["revogado"]:
        return False
    if str(registro["user_id"]) != str(user_id):
        return False
    return registro["expira_em"] > time.time()


def _assinar(claims):
    return signing.dumps(claims, salt=_SALT, compress=True)


def _ler_assinado(token, tipo, ttl):
    if not token or not isinstance(token, str) or len(token) > 4096:
        return None
    try:
        claims = signing.loads(token, salt=_SALT, max_age=ttl)
    except signing.BadSignature:
        return None
    if not isinstance(claims, dict) or claims.get("tipo") != tipo:
        return None
    if float(claims.get("exp") or 0) <= time.time():
        return None
    return claims


def _claims_base(sessao, familia_id):
    papel = sessao.get("papel") or "aluno"
    return {
        "sub": sessao["user_id"],
        "papel": papel,
        "cod_aluno": sessao.get("cod_aluno"),
        "cod_instrutor": sessao.get("cod_instrutor"),
        "academia_id": sessao.get("academia_id"),
        "nome": sessao.get("nome_exibicao") or "",
        "academia_nome": sessao.get("academia_nome") or "",
        "familia": familia_id,
    }


def emitir_par(sessao, familia_id, geracao):
    """Par acesso+refresh para a familia/geracao atuais."""
    base = _claims_base(sessao, familia_id)
    agora = int(time.time())
    acesso = _assinar({**base, "tipo": "acesso",
                       "exp": agora + acesso_ttl()})
    refresh = _assinar({**base, "tipo": "refresh",
                        "geracao": geracao,
                        "exp": agora + refresh_ttl()})
    return {
        "access_token": acesso,
        "refresh_token": refresh,
        "expira_em_segundos": acesso_ttl(),
        "tipo_token": "Bearer",
    }


def iniciar_sessao(sessao, rotulo=""):
    """Login: familia nova, geracao 1, par de tokens."""
    familia_id = secrets.token_urlsafe(32)
    papel_app = {
        "instrutor": "instrutor_app",
        "admin": "admin_app",
    }.get(sessao.get("papel"), PAPEL_APP)
    _criar_registro(familia_id, sessao["user_id"],
                    sessao.get("academia_id"), rotulo, papel_app)
    return emitir_par(sessao, familia_id, 1)


def ler_acesso(token):
    claims = _ler_assinado(token, "acesso", acesso_ttl())
    if claims is None:
        return None
    if not familia_valida(claims.get("familia"), claims.get("sub")):
        return None
    return claims


def rotacionar_refresh(token):
    """Refresh valido -> (sessao, novo par); invalido -> None.

    Reuso de geracao antiga revoga a familia inteira: ou o token
    foi roubado, ou o aparelho perdeu a rotacao; nos dois casos
    o caminho seguro e entrar de novo com a senha.
    """
    claims = _ler_assinado(token, "refresh", refresh_ttl())
    if claims is None:
        return None
    familia_id = str(claims.get("familia") or "")
    registro = _ler_registro(familia_id)
    if registro is None or registro["revogado"]:
        return None
    if str(registro["user_id"]) != str(claims.get("sub")):
        return None
    if registro["expira_em"] <= time.time():
        return None
    geracao_token = int(claims.get("geracao") or 0)
    if geracao_token < registro["geracao"]:
        revogar_familia(familia_id)
        logger.warning(
            "Refresh do app reusado apos rotacao; familia revogada")
        return None
    if geracao_token != registro["geracao"]:
        return None
    nova_geracao = registro["geracao"] + 1
    if not _avancar_geracao(familia_id, registro, nova_geracao):
        # Corrida: outro pedido rotacionou primeiro. O perdedor
        # nao ganha par novo com a geracao velha.
        return None
    sessao = {
        "user_id": claims["sub"],
        "papel": claims.get("papel") or "aluno",
        "cod_aluno": claims.get("cod_aluno"),
        "cod_instrutor": claims.get("cod_instrutor"),
        "academia_id": claims.get("academia_id"),
        "nome_exibicao": claims.get("nome") or "",
        "academia_nome": claims.get("academia_nome") or "",
    }
    return sessao, emitir_par(sessao, familia_id, nova_geracao)


def _avancar_geracao(familia_id, registro, nova_geracao):
    familia_hash = _hash("app-familia:" + familia_id)
    if _tabela_disponivel():
        # Update condicional na geracao: repetir apos erro de
        # conexao nao rotaciona duas vezes (a segunda tentativa
        # nao encontra a geracao antiga). Erro persistente e
        # transitorio (503), nao refresh invalido.
        afetados = _com_retry(lambda: (
            DispositivoConfiavel.objects.using(_alias())
            .filter(familia_hash=familia_hash, papel__in=PAPEIS_APP,
                    geracao=registro["geracao"],
                    revogado_em__isnull=True)
            .update(geracao=nova_geracao,
                    expira_em=timezone.now() + timedelta(
                        seconds=refresh_ttl()))))
        if afetados == 1:
            return True
        if afetados == 0 and _ler_registro(familia_id) is not None:
            return False
    dados = cache.get(_chave_cache(familia_hash))
    if isinstance(dados, dict):
        if dados.get("geracao") != registro["geracao"]:
            return False
        dados["geracao"] = nova_geracao
        dados["expira_em"] = time.time() + refresh_ttl()
        _gravar_registro(familia_id, dados)
        return True
    # Registro so existia no banco e a atualizacao nao pegou:
    # nao inventa sucesso.
    return False


def revogar_por_refresh(token):
    claims = _ler_assinado(token, "refresh", refresh_ttl())
    if claims:
        revogar_familia(str(claims.get("familia") or ""))
