"""Compatibilidade (Fase 2): importacao/onboarding vive em
``aluno.dominios.academia.importacao_views``. So reexportacao.
"""

from .dominios.academia.importacao_views import (  # noqa: F401
    completar_cadastro,
    conferencia_instrutor,
    importacao_view,
    modelo_planilha,
)
