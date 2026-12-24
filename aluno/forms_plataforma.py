"""Compatibilidade (Fase 2): ``forms_plataforma`` vive em
``aluno.dominios.plataforma.forms_plataforma``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.plataforma.forms_plataforma import (  # noqa: F401
    PLANOS_SAAS,
    MODULOS_PAGAMENTO,
    _digitos,
    AcademiaForm,
    ConfiguracaoForm,
    configuracao_inicial,
    modulos_pagamento_efetivos,
)
