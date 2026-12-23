"""Escritas ORM de notificacoes."""

from .base import *  # noqa: F401,F403
from .base import _escrever, _carimbar

def gravar_notificacoes(linhas, fallback_supabase):
    """Grava as notificacoes de uma vez; retorna quantas foram."""
    linhas = [_carimbar(dict(linha)) for linha in linhas]
    if not linhas:
        return 0

    def escrita():
        agora = timezone.now()
        NotificacaoEspelho.objects.using(ALIAS_ERP).bulk_create([
            NotificacaoEspelho(criado_em=agora, **linha)
            for linha in linhas
        ])
        return len(linhas)

    return _escrever(
        "notificacoes", escrita, lambda: fallback_supabase(linhas))

def marcar_notificacoes_lidas(papel, codigo, ids, fallback_supabase):
    """Marca lidas so as do destinatario; retorna quantas mudaram.

    O escopo por papel/codigo e decidido pela view a partir da
    sessao, nunca pelo cliente. Admin e destinatario unico com
    codigo nulo, como na leitura.
    """
    def escrita():
        query = _filtrar_tenant(
            NotificacaoEspelho.objects.using(ALIAS_ERP)).filter(
            destinatario_papel=papel, lida=False)
        if papel == "admin":
            query = query.filter(destinatario_codigo__isnull=True)
        else:
            query = query.filter(destinatario_codigo=codigo)
        if ids:
            query = query.filter(id__in=ids)
        return query.update(lida=True, lida_em=timezone.now())

    return _escrever(
        "notificacoes lidas", escrita, fallback_supabase,
        idempotente=True)
