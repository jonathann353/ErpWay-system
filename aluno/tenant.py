"""Compatibilidade (Fase 2): ``tenant`` vive em
``aluno.dominios.core.tenant``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.core.tenant import (  # noqa: F401
    _INATIVO,
    _contexto,
    definir,
    restaurar,
    limpar,
    ativo,
    academia_id,
    escopo,
    linha_do_tenant,
    filtrar_linhas,
)
