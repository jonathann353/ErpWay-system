"""Sessões no PostgreSQL ``erp`` (C01), com degradação honesta.

Antes, a sessão vivia no SQLite ``default`` efêmero: restart ou
segundo worker derrubava todo mundo e o deploy nem criava a
tabela. Agora o model de sessão é roteado para o alias ``erp``
(ver ``database_router``) e a tabela ``django_session`` nasce
pela migration ``aluno.0014`` no ritual de sempre
(``migrate aluno --database=erp``).

Pré-migration (tabela ainda ausente) ou falha transitória de
confirmação, a sessão degrada para cookie assinado: login não
quebra, nada é gravado no SQLite efêmero e o estado é declarado
em log. Assim que a tabela existe, o banco assume sem reiniciar
(ausência/transitório nunca viram cache permanente).
"""

import logging

from django.conf import settings
from django.contrib.sessions.backends import db, signed_cookies

logger = logging.getLogger(__name__)

# Só presença confirmada entra no cache do processo.
_tabela_confirmada = {}


def _alias_sessoes():
    return "erp" if "erp" in settings.DATABASES else "default"


def tabela_sessoes_disponivel():
    """True somente com django_session confirmada no alias."""
    alias = _alias_sessoes()
    if _tabela_confirmada.get(alias):
        return True
    from aluno.dominios.core import schema

    estado = schema.estado_tabelas(alias, ("django_session",))
    if estado == schema.DISPONIVEL:
        _tabela_confirmada[alias] = True
        return True
    logger.warning(
        "Tabela de sessões %s em %s; sessão degradada para "
        "cookie assinado até a migration 0014 ser aplicada",
        estado, alias)
    return False


class SessionStore(db.SessionStore):
    """Banco quando a tabela existe; cookie assinado antes disso."""

    def _delegado(self):
        delegado = signed_cookies.SessionStore(self.session_key)
        delegado._session_cache = getattr(
            self, "_session_cache", {})
        return delegado

    def _absorver(self, delegado):
        # db.SessionStore.session_key e property sobre _session_key.
        self._session_key = delegado.session_key
        self._session_cache = delegado._session_cache
        self.modified = delegado.modified
        self.accessed = delegado.accessed

    def load(self):
        if tabela_sessoes_disponivel():
            return super().load()
        delegado = self._delegado()
        dados = delegado.load()
        self._absorver(delegado)
        return dados

    def exists(self, session_key):
        if tabela_sessoes_disponivel():
            return super().exists(session_key)
        return self._delegado().exists(session_key)

    def create(self):
        if tabela_sessoes_disponivel():
            return super().create()
        delegado = self._delegado()
        delegado.create()
        self._absorver(delegado)

    def save(self, must_create=False):
        if tabela_sessoes_disponivel():
            return super().save(must_create=must_create)
        delegado = self._delegado()
        delegado.save(must_create=must_create)
        self._absorver(delegado)

    def delete(self, session_key=None):
        if tabela_sessoes_disponivel():
            return super().delete(session_key)
        delegado = self._delegado()
        delegado.delete(session_key)
        self._absorver(delegado)

    def cycle_key(self):
        if tabela_sessoes_disponivel():
            return super().cycle_key()
        delegado = self._delegado()
        delegado.cycle_key()
        self._absorver(delegado)

    def flush(self):
        if tabela_sessoes_disponivel():
            return super().flush()
        delegado = self._delegado()
        delegado.flush()
        self._absorver(delegado)
