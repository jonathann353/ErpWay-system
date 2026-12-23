"""Compatibilidade (Fase 2): ``pix`` vive em
``aluno.dominios.pagamentos.pix``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.pagamentos.pix import (  # noqa: F401
    FUSO,
    STATUS_INTENCAO,
    STATUS_PENDENTES,
    STATUS_APROVADO,
    STATUS_CANCELADO,
    STATUS_EXPIRADO,
    STATUS_RECUSADO,
    STATUS_TERMINAIS,
    _CANONICO,
    TRANSICOES,
    _REFERENCIA_RE,
    normalizar_status,
    eh_pendente,
    eh_aprovado,
    eh_terminal,
    origens_permitidas,
    competencia_atual,
    centavos,
    referencia,
    chave_idempotencia,
    mp_id_intencao,
    interpretar_referencia,
    mesma_competencia,
    mascarar_id,
)
