"""Escritas ORM de contas de usuario."""

from .base import *  # noqa: F401,F403
from .base import _escrever

def atualizar_senha_usuario(user_id, novo_hash, fallback_supabase):
    """Grava o hash forte migrado no login; retorna linhas."""
    def escrita():
        return get_user_model().objects.using(ALIAS_ERP).filter(
            id=user_id).update(password=novo_hash)

    return _escrever(
        "auth_user (hash de senha)", escrita, fallback_supabase,
        idempotente=True)

def criar_usuario(dados, fallback_supabase):
    """Cria usuario de ``auth_user``; retorna o id pelo ORM.

    A coluna extra ``possui_pagamento`` nao e escrita aqui, como na
    leitura: vale o default do banco. ``date_joined`` nasce com
    carimbo ciente de fuso no caminho ORM.
    """
    dados = dict(dados)

    def escrita():
        campos = {
            chave: dados[chave]
            for chave in (
                "username", "email", "password", "is_superuser",
                "is_staff", "is_active", "first_name", "last_name",
            )
            if chave in dados
        }
        campos["date_joined"] = timezone.now()
        usuario = get_user_model().objects.using(ALIAS_ERP).create(
            **campos)
        return usuario.id

    return _escrever(
        "auth_user (cadastro)", escrita,
        lambda: fallback_supabase(dados))
