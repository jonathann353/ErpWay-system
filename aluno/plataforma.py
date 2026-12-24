"""Compatibilidade (Fase 2): ``plataforma`` vive em
``aluno.dominios.plataforma.plataforma``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.plataforma.plataforma import (  # noqa: F401
    PAPEIS,
    PAPEIS_ATIVOS,
    MODULOS_PADRAO,
    MODULOS_IMPLEMENTADOS,
    LIMITES_ALUNOS_ATIVOS_PLANO,
    modulo_implementado,
    limite_alunos_ativos,
    CONFIG_PADRAO_ACADEMIA,
    AcademiaDivergente,
    configuracao_academia,
    modulos_academia,
    modulo_ativo,
    exigir_mesma_academia,
    filtrar_da_academia,
)
