"""Compatibilidade (Fase 2): ``convites`` vive em
``aluno.dominios.contas.convites``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.contas.convites import (  # noqa: F401
    logger,
    CONVITE_DIAS,
    TABELA_VINCULO,
    TABELA_PRIMEIRO_ACESSO,
    MOTIVO_SMTP_NAO_CONFIGURADO,
    MOTIVO_MIGRATION_PENDENTE,
    MOTIVO_FALHA_ENVIO,
    MOTIVO_MIGRATION_0005_PENDENTE,
    MOTIVOS_ROTULOS,
    alias,
    _tabela_disponivel,
    vinculo_disponivel,
    primeiro_acesso_disponivel,
    email_configurado,
    motivo_envio_pendente,
    emitir,
    link_aceite,
    _corpo_email,
    tentar_enviar,
    PAPEIS_PRIMEIRO_ACESSO,
    motivo_primeiro_acesso_pendente,
    _escopo_primeiro_acesso,
    pendente_primeiro_acesso,
    emitir_primeiro_acesso,
    revogar_primeiro_acesso,
    link_primeiro_acesso,
    _corpo_email_primeiro_acesso,
    tentar_enviar_primeiro_acesso,
)
