"""Compatibilidade (Fase 2): ``mercadopago_diag`` vive em
``aluno.dominios.pagamentos.mercadopago_diag``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.pagamentos.mercadopago_diag import (  # noqa: F401
    API_BASE,
    tipo_credencial,
    _mascarar,
    resumir_erro_mp,
    cpf_valido,
    _get,
    diagnosticar_conta,
)
