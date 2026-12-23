"""Compatibilidade (Fase 2): ``onboarding`` vive em
``aluno.dominios.academia.onboarding``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.academia.onboarding import (  # noqa: F401
    ESSENCIAIS,
    ErroOnboarding,
    alias,
    disponivel,
    registro,
    campos_faltantes,
    obter_ou_criar,
    _auditar,
    completar,
    adiar_lembrete,
    ok_instrutor,
    sinalizar,
    _conferencia_aluno,
    validar_admin,
    validar_lote_admin,
    resolver_ou_devolver,
    fila,
)
