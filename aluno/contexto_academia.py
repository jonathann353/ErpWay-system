"""Compatibilidade (Fase 2): ``contexto_academia`` vive em
``aluno.dominios.core.contexto_academia``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.core.contexto_academia import (  # noqa: F401
    estado_academia,
)
