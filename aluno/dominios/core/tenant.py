"""Contexto de tenant (academia) da requisicao (B01).

O academia_id nunca vem do formulario nem da URL: nasce no
servidor -- vinculo admin-academia, registro do aluno/instrutor
vinculado, convite ou pagamento do webhook -- e fica neste
contexto durante a requisicao. As camadas de leitura/escrita
(``leituras_orm``/``escritas_orm``) filtram e carimbam por ele.

Estados possiveis:

- contexto inativo: fora de requisicao de academia (login, dono,
  comando, teste unitario da camada). Sem filtro de tenant.
- contexto ativo com academia_id: so dados daquela academia.
- contexto ativo com academia_id None: escopo legado. Admin sem
  vinculo (superusuario antigo) e registros ainda sem academia
  so enxergam o legado (academia_id nulo), nunca dados de uma
  academia vinculada. Apos backfill + vinculo, o legado some.
"""

import contextvars
from contextlib import contextmanager

_INATIVO = object()
_contexto = contextvars.ContextVar("erp_academia_id", default=_INATIVO)


def definir(academia_id):
    """Ativa o escopo e devolve o token para restaurar depois."""
    if academia_id is not None:
        academia_id = int(academia_id)
    return _contexto.set(academia_id)


def restaurar(token):
    _contexto.reset(token)


def limpar():
    _contexto.set(_INATIVO)


def ativo():
    return _contexto.get() is not _INATIVO


def academia_id():
    """academia_id do escopo, ou None (legado/inativo)."""
    valor = _contexto.get()
    return None if valor is _INATIVO else valor


@contextmanager
def sem_escopo():
    """Contexto inativo temporario (login: tenant ainda nao existe).

    O login troca de conta: o escopo da sessao anterior (legado
    nulo ou outra academia) nao pode filtrar a busca do registro
    pelo ID_auth, senao aluno/instrutor ja vinculado some depois
    do backfill e o login diz "nao vinculado".
    """
    token = _contexto.set(_INATIVO)
    try:
        yield
    finally:
        _contexto.reset(token)


@contextmanager
def escopo(valor):
    token = definir(valor)
    try:
        yield
    finally:
        restaurar(token)


def linha_do_tenant(linha):
    """True se a linha dict pertence ao escopo ativo.

    Linha sem a chave academia_id (select parcial ou banco ainda
    sem a coluna da migration 0006): com academia vinculada o
    escopo fecha (fail closed, nao vaza); no legado, mantem o
    comportamento anterior a 0006.
    """
    if not ativo():
        return True
    if not isinstance(linha, dict) or "academia_id" not in linha:
        return academia_id() is None
    valor = linha.get("academia_id")
    if valor is not None:
        try:
            valor = int(valor)
        except (TypeError, ValueError):
            return False
    return valor == academia_id()


def filtrar_linhas(linhas):
    if not ativo() or not isinstance(linhas, (list, tuple)):
        return linhas
    return [linha for linha in linhas if linha_do_tenant(linha)]


def filtrar_query_supabase(query, coluna_existe=True):
    """Predicado de academia numa escrita/leitura do fallback.

    O cliente Supabase usa chave secreta: RLS nao protege esse
    caminho, entao o academia_id precisa ir no predicado (H02).
    Escopo legado (academia_id nulo) so atinge linhas legadas.
    Pre-0006 a coluna nao existe: nao filtra (isolamento ativa
    ao aplicar a migration, como no caminho ORM).
    """
    if not ativo() or not coluna_existe:
        return query
    if academia_id() is None:
        return query.is_("academia_id", "null")
    return query.eq("academia_id", academia_id())
