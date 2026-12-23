"""Compatibilidade (Fase 2): ``middleware`` vive em
``aluno.dominios.core.middleware``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.core.middleware import (  # noqa: F401
    _PUBLICOS,
    _LIVRES_BLOQUEIO,
    _LIVRES_SOMENTE_LEITURA,
    _METODOS_ESCRITA,
    MENSAGEM_SOMENTE_LEITURA,
    SimpleUserMiddleware,
    _recusa_somente_leitura,
    _bloqueio_academia,
    _alias_plataforma,
    _conta_ativa,
    _revalidar_sessao,
    _revalidar_registro,
)
