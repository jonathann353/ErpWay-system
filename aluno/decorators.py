"""Compatibilidade (Fase 2): ``decorators`` vive em
``aluno.dominios.core.decorators``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.core.decorators import (  # noqa: F401
    login_required_custom,
)
