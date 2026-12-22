"""Leituras ERP-only da Fase 1 pelo ORM, com fallback Supabase.

Migram nesta etapa somente as tabelas que so o ERP le/escreve e que
tem model espelho ou model built-in sustentado pelo DDL real:
``planos``, ``pagamentos``, ``notificacoes``, ``aulas_experimentais``
e ``auth_user``. Escritas continuam exatamente onde estavam
(Supabase/Mercado Pago/API Flask); nao ha dual-write.

Contrato de retorno: listas/dicts no mesmo formato que o PostgREST
entregava as views (FK ``aluno_id`` volta como ``aluno``, ``Decimal``
volta como numero e data/hora volta como texto ISO). Assim nenhuma
tela muda de comportamento por trocar a fonte da leitura.

Fallback: sem o alias ``erp`` configurado, a leitura usa o caminho
Supabase atual. Se o ORM estiver configurado e falhar, a falha e
registrada (so a classe do erro, sem dado pessoal) e a leitura cai
para o Supabase, que le o mesmo banco: nunca dado velho em silencio.
Se os dois falharem, a excecao do fallback sobe para a degradacao
que cada view ja tinha.
"""

import logging
from datetime import date, datetime, time
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connections

from .models_espelho import (
    AulaExperimentalEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    PlanoEspelho,
)

logger = logging.getLogger(__name__)

ALIAS_ERP = "erp"


def orm_configurado():
    """True somente com flag ligada e alias presente nas conexoes."""
    return bool(getattr(settings, "ERP_ORM_CONFIGURADO", False)) and (
        ALIAS_ERP in connections
    )


def _normalizar_linha(linha):
    """Dict do ORM no formato que as views recebiam do PostgREST."""
    normalizada = {}
    for chave, valor in dict(linha).items():
        # FK do model espelho: aluno_id -> aluno (nome da coluna).
        if chave.endswith("_id") and chave[:-3] in ("aluno",):
            chave = chave[:-3]
        if isinstance(valor, Decimal):
            valor = float(valor)
        elif isinstance(valor, (datetime, date, time)):
            valor = valor.isoformat()
        normalizada[chave] = valor
    return normalizada


def _normalizar(linhas):
    return [_normalizar_linha(linha) for linha in linhas]


def _ler(descricao, consulta_orm, fallback_supabase):
    """Le pelo ORM quando configurado; senao, pelo caminho atual."""
    if not orm_configurado():
        return fallback_supabase()
    try:
        return consulta_orm()
    except Exception as erro:
        # Sem traceback com parametros: so a classe do erro e a
        # leitura afetada. O fallback le o mesmo banco pelo Supabase.
        logger.warning(
            "Leitura ORM de %s falhou (%s); usando fallback Supabase",
            descricao,
            type(erro).__name__,
        )
        return fallback_supabase()


def planos(fallback_supabase):
    """Todos os planos, na ordem de id (como o select atual)."""
    return _ler(
        "planos",
        lambda: _normalizar(
            PlanoEspelho.objects.using(ALIAS_ERP).order_by("id").values()
        ),
        fallback_supabase,
    )


def plano_por_id(cod_plano, fallback_supabase):
    """Um plano pelo id, ou dict vazio quando nao existe."""
    def consulta():
        linhas = _normalizar(
            PlanoEspelho.objects.using(ALIAS_ERP)
            .filter(id=cod_plano)
            .values()[:1]
        )
        return linhas[0] if linhas else {}

    return _ler("plano por id", consulta, fallback_supabase)


def pagamentos_dashboard(fallback_supabase):
    """Todos os pagamentos dos KPIs, recentes primeiro, sem teto."""
    return _ler(
        "pagamentos do dashboard",
        lambda: _normalizar(
            PagamentoEspelho.objects.using(ALIAS_ERP)
            .order_by("-criado_em", "-id")
            .values("aluno_id", "valor", "status", "criado_em")
        ),
        fallback_supabase,
    )


def pagamentos_do_aluno(cod_aluno, fallback_supabase):
    """Pagamentos de um aluno, recentes primeiro."""
    return _ler(
        "pagamentos do aluno",
        lambda: _normalizar(
            PagamentoEspelho.objects.using(ALIAS_ERP)
            .filter(aluno_id=cod_aluno)
            .order_by("-criado_em", "-id")
            .values()
        ),
        fallback_supabase,
    )


def pagamentos_recentes(limite, fallback_supabase):
    """Pagamentos recentes para relatorio, com o limite pedido."""
    return _ler(
        "pagamentos recentes",
        lambda: _normalizar(
            PagamentoEspelho.objects.using(ALIAS_ERP)
            .order_by("-criado_em", "-id")
            .values()[:limite]
        ),
        fallback_supabase,
    )


def pagamento_por_mp_payment_id(mp_payment_id, fallback_supabase):
    """Um pagamento pelo id do Mercado Pago, ou dict vazio."""
    def consulta():
        linhas = _normalizar(
            PagamentoEspelho.objects.using(ALIAS_ERP)
            .filter(mp_payment_id=str(mp_payment_id))
            .values()[:1]
        )
        return linhas[0] if linhas else {}

    return _ler("pagamento por mp_payment_id", consulta, fallback_supabase)


def aulas_experimentais(fallback_supabase, cod_instrutor=None, limite=20):
    """Agenda de aulas experimentais; do instrutor quando informado.

    Admin ve a agenda geral ordenada por data; instrutor ve so as
    aulas dele, por data e hora. O escopo por papel continua sendo
    decidido pela view, nunca pelo cliente.
    """
    def consulta():
        query = AulaExperimentalEspelho.objects.using(ALIAS_ERP)
        if cod_instrutor is not None:
            query = query.filter(cod_instrutor=cod_instrutor).order_by(
                "data_aula", "hora_aula", "id"
            )
        else:
            query = query.order_by("data_aula", "hora_aula", "id")
        return _normalizar(query.values()[:limite])

    return _ler("aulas experimentais", consulta, fallback_supabase)


def notificacoes_do_destinatario(papel, codigo, fallback_supabase):
    """(linhas recentes, total nao lidas) so do destinatario.

    Admin e destinatario unico com codigo nulo; instrutor/aluno so
    recebem as proprias. Pagamento continua notificando so o admin
    porque quem grava os destinatarios nao mudou.
    """
    def consulta():
        query = NotificacaoEspelho.objects.using(ALIAS_ERP).filter(
            destinatario_papel=papel
        )
        if papel == "admin":
            query = query.filter(destinatario_codigo__isnull=True)
        else:
            query = query.filter(destinatario_codigo=codigo)
        linhas = _normalizar(query.order_by("-id").values()[:30])
        nao_lidas = query.filter(lida=False).count()
        return linhas, nao_lidas

    return _ler("notificacoes", consulta, fallback_supabase)


def usuario_por_username(username, fallback_supabase):
    """Linha de auth_user pelo username, ou dict vazio.

    Usa o model built-in do Django no alias ``erp``; a coluna extra
    ``possui_pagamento`` do DDL nao e lida nem escrita aqui. A
    escrita do hash migrado continua no Supabase nesta etapa.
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
