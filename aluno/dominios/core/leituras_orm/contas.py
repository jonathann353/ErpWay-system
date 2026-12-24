"""Leituras ORM de contas e notificacoes."""

from django.contrib.auth import get_user_model

from ....models_espelho import NotificacaoEspelho
from .base import (
    ALIAS_ERP, _campo_filtro, _consultar, _filtrar_tenant, _ler,
    _normalizar, _valores,
    orm_configurado,
)

def notificacoes_do_destinatario(papel, codigo, fallback_supabase):
    """(linhas recentes, total nao lidas) so do destinatario.

    Admin e destinatario unico com codigo nulo; instrutor/aluno so
    recebem as proprias. Pagamento continua notificando so o admin
    porque quem grava os destinatarios nao mudou.
    """
    def consulta():
        query = _filtrar_tenant(NotificacaoEspelho.objects.using(ALIAS_ERP)).filter(
            destinatario_papel=papel
        )
        if papel == "admin":
            query = query.filter(destinatario_codigo__isnull=True)
        else:
            query = query.filter(destinatario_codigo=codigo)
        linhas = _normalizar(_valores(
            query.order_by("-id"), NotificacaoEspelho)[:30])
        nao_lidas = query.filter(lida=False).count()
        return linhas, nao_lidas

    return _ler("notificacoes", consulta, fallback_supabase)


def usuario_por_username(username, fallback_supabase):
    """Linha de auth_user pelo username, ou dict vazio.

    Usa o model built-in do Django no alias ``erp``; a coluna extra
    ``possui_pagamento`` do DDL nao e lida nem escrita aqui.
    """
    def consulta():
        usuario = get_user_model()
        linhas = _normalizar(
            usuario.objects.using(ALIAS_ERP)
            .filter(username=username)
            .values(
                "id", "password", "last_login", "is_superuser",
                "username", "first_name", "last_name", "email",
                "is_staff", "is_active", "date_joined",
            )[:1]
        )
        return linhas[0] if linhas else {}

    return _ler("auth_user por username", consulta, fallback_supabase)


def codigo_por_id_auth(tabela, user_id, fallback):
    """cod_aluno/cod_instrutor vinculado ao auth_user, ou None."""
    coluna_codigo = "cod_aluno" if tabela == "aluno" else "cod_instrutor"
    campo = _campo_filtro(tabela, "ID_auth")

    def consulta():
        linhas = _consultar(tabela, {campo: user_id}, limite=1)
        return linhas[0].get(coluna_codigo) if linhas else None

    return _ler(f"{tabela} por ID_auth", consulta, fallback)


def registro_por_id_auth(tabela, user_id, fallback):
    """Linha aluno/instrutor vinculada ao auth_user, ou dict vazio.

    Usada no login, antes de existir escopo: e dela que nascem o
    codigo da sessao e o academia_id do tenant.
    """
    campo = _campo_filtro(tabela, "ID_auth")

    def consulta():
        linhas = _consultar(tabela, {campo: user_id}, limite=1)
        return linhas[0] if linhas else {}

    return _ler(f"{tabela} por ID_auth (registro)", consulta, fallback)


def registros_por_id_auth(tabela, user_id, fallback):
    """Linhas aluno/instrutor vinculadas ao auth_user (ate 3).

    Login usa a lista para recusar ID_auth duplicado em vez de
    escolher o primeiro registro em silencio.
    """
    campo = _campo_filtro(tabela, "ID_auth")

    def consulta():
        return _consultar(tabela, {campo: user_id}, limite=3)

    return _ler(f"{tabela} por ID_auth (registros)", consulta, fallback)
