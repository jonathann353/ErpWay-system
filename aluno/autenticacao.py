"""Compatibilidade (Fase 2): ``autenticacao`` vive em
``aluno.dominios.contas.autenticacao``. So reexportacao; codigo
novo importa do dominio.
"""

from .dominios.contas.autenticacao import (  # noqa: F401
    logger,
    PAPEL_DONO_PLATAFORMA,
    PAPEIS_ACADEMIA,
    LOGIN_ERRO_GENERICO,
    LOGIN_BLOQUEIO,
    usernames_dono,
    allowlist_configurada,
    eh_dono_plataforma,
    _supabase,
    buscar_usuario,
    criar_usuario,
    conta_ativa,
    senha_confere_e_migra,
    _chave_tentativas,
    login_bloqueado,
    login_registrar_falha,
    login_limpar_falhas,
)
