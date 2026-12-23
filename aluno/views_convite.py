"""Compatibilidade (Fase 2): o aceite de convite vive em
``aluno.dominios.contas.convites_views``. So reexportacao.
"""

from .dominios.contas.convites_views import (  # noqa: F401
    convite_aceitar,
    convite_primeiro_acesso_aceitar,
)
