"""Escritas ERP-only da Fase 1 pelo ORM, com fallback Supabase seguro.

Migram nesta etapa somente as tabelas que so o ERP escreve e que tem
model espelho ou model built-in sustentado pelo DDL real: ``planos``,
``pagamentos``, ``notificacoes``, ``aulas_experimentais`` e
``auth_user``. Tabelas compartilhadas com a API Flask (``aluno``,
``instrutor``, ``treino``, ``exercicio``, ``avaliacao_fisica``)
continuam exatamente onde estavam. Nao ha dual-write: cada escrita
vai para um caminho so.

Regra do fallback, para nunca duplicar Pix, pagamento, notificacao,
agenda, plano ou usuario:

- Sem o alias ``erp`` configurado, a escrita usa o caminho Supabase
  atual, sem mudanca visivel.
- Com ORM configurado, a conexao e conferida antes de qualquer
  escrita (``ensure_connection``). Se ela nao abre, nenhuma escrita
  foi tentada e o fallback Supabase, que grava no mesmo banco, e
  seguro.
- Depois que a escrita ORM comeca, falha em insercao NAO cai para o
  Supabase: o resultado e ambiguo (pode ter gravado) e repetir
  duplicaria. A excecao sobe para o tratamento que a view ja tinha.
- Atualizacoes idempotentes (status do pagamento, notificacao lida,
  edicao de plano, hash de senha) podem cair para o Supabase mesmo
  apos falha, porque repetir leva ao mesmo estado final.
- O registro do Pix e idempotente pela chave unica
  ``mp_payment_id``: ``get_or_create`` nunca cria segundo registro
  para o mesmo pagamento do Mercado Pago, nem na repeticao da view.
"""

import logging
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connections
from django.utils import timezone
from django.utils.text import slugify

from .leituras_orm import ALIAS_ERP, orm_configurado
from .models_espelho import (
    AulaExperimentalEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    PlanoEspelho,
)

logger = logging.getLogger(__name__)

STATUS_APROVADO = ("approved", "aprovado")


def _conexao_disponivel():
    """True se a conexao ORM abre antes de qualquer escrita."""
    try:
        connections[ALIAS_ERP].ensure_connection()
        return True
    except Exception as erro:
        logger.warning(
            "Conexao ORM indisponivel antes da escrita (%s); "
            "usando fallback Supabase",
            type(erro).__name__,
        )
        return False


def _escrever(descricao, escrita_orm, fallback_supabase,
              idempotente=False):
    """Escreve pelo ORM quando seguro; senao, pelo caminho atual.

    ``fallback_supabase`` e chamado sem argumentos; quem precisa de
    dados enriquecidos (slug do plano, carimbo do pagamento) fecha o
    lambda sobre o dict ja preparado pela funcao chamadora.
    """
    if not orm_configurado():
        return fallback_supabase()
    if not _conexao_disponivel():
        return fallback_supabase()
    try:
        return escrita_orm()
    except Exception as erro:
        if idempotente:
            logger.warning(
                "Escrita ORM idempotente de %s falhou (%s); "
                "usando fallback Supabase",
                descricao,
                type(erro).__name__,
            )
            return fallback_supabase()
        # Insercao com resultado ambiguo: repetir no Supabase pode
        # duplicar. Registra so a classe do erro e propaga.
        logger.warning(
            "Escrita ORM de %s falhou (%s); sem fallback para nao "
            "duplicar",
            descricao,
            type(erro).__name__,
        )
        raise


def _decimal(valor):
    return Decimal(str(valor))


def salvar_plano(dados, plano_id, fallback_supabase):
    """Cria ou atualiza plano; retorna o id quando cria pelo ORM.

    O DDL real exige ``slug`` unico e ``duracao_meses``, que o
    formulario nao pede: na criacao, o slug nasce do nome (com
    sufixo se ja existir, no caminho ORM) e a duracao e mensal.
    Os dois campos tambem vao no fallback, porque sem eles o insert
    atual seria recusado pelo banco.
    """
    dados = dict(dados)
    if plano_id:
        def escrita():
            agora = timezone.now()
            return PlanoEspelho.objects.using(ALIAS_ERP).filter(
                id=int(plano_id)
            ).update(
                nome=dados["nome"],
                valor_mensal=_decimal(dados["valor_mensal"]),
                matricula=_decimal(dados.get("matricula") or 0),
                atualizado_em=agora,
            )

        return _escrever(
            "plano (edicao)", escrita,
            lambda: fallback_supabase(dados), idempotente=True)

    dados.setdefault("slug", slugify(dados["nome"]) or "plano")
    dados.setdefault("duracao_meses", 1)

    def escrita():
        slug_base = dados["slug"]
        slug = slug_base
        sufixo = 2
        while PlanoEspelho.objects.using(ALIAS_ERP).filter(
                slug=slug).exists():
            slug = f"{slug_base}-{sufixo}"
            sufixo += 1
        agora = timezone.now()
        plano = PlanoEspelho.objects.using(ALIAS_ERP).create(
            slug=slug,
            nome=dados["nome"],
            duracao_meses=dados["duracao_meses"],
            valor_mensal=_decimal(dados["valor_mensal"]),
            matricula=_decimal(dados.get("matricula") or 0),
            criado_em=agora,
            atualizado_em=agora,
        )
        return plano.id

    return _escrever(
        "plano (criacao)", escrita, lambda: fallback_supabase(dados))


def agendar_aula_experimental(dados, fallback_supabase):
    """Agenda aula experimental; retorna o id quando cria pelo ORM."""
    dados = dict(dados)

    def escrita():
        aula = AulaExperimentalEspelho.objects.using(ALIAS_ERP).create(
            criado_em=timezone.now(), **dados)
        return aula.id

    return _escrever(
        "aula experimental", escrita,
        lambda: fallback_supabase(dados))


def gravar_notificacoes(linhas, fallback_supabase):
    """Grava as notificacoes de uma vez; retorna quantas foram."""
    linhas = [dict(linha) for linha in linhas]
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
        query = NotificacaoEspelho.objects.using(ALIAS_ERP).filter(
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


def registrar_pagamento(registro, fallback_supabase):
    """Registra o Pix gerado, idempotente por ``mp_payment_id``.

    Se o registro ja existe (repeticao apos falha ambigua, webhook
    que chegou antes), devolve o existente sem sobrescrever status
    nem QR: valor velho nunca se passa pelo atual e aprovado nunca
    volta a pendente por esta via. ``data_pagamento`` nasce nula:
    pendente nao prova pagamento (o default ``now()`` do DDL e a
    divergencia conhecida); quem aprova carimba em
    :func:`atualizar_status_pagamento`.
    """
    registro = dict(registro)

    def escrita():
        agora = timezone.now()
        padroes = {
            "aluno_id": registro["aluno"],
            "email": registro["email"],
            "valor": _decimal(registro["valor"]),
            "status": registro.get("status") or "pending",
            "qr_code": registro.get("qr_code"),
            "qr_code_base64": registro.get("qr_code_base64"),
            "criado_em": agora,
            "atualizado_em": agora,
            "data_pagamento": None,
        }
        try:
            pagamento, _criado = PagamentoEspelho.objects.using(
                ALIAS_ERP).get_or_create(
                    mp_payment_id=str(registro["mp_payment_id"]),
                    defaults=padroes)
        except IntegrityError:
            # Corrida entre duas gravacoes do mesmo Pix: a chave
            # unica ja decidiu; devolve o registro vencedor.
            pagamento = PagamentoEspelho.objects.using(ALIAS_ERP).get(
                mp_payment_id=str(registro["mp_payment_id"]))
        return pagamento.id

    return _escrever(
        "pagamento (registro do Pix)", escrita,
        lambda: fallback_supabase(registro))


def atualizar_status_pagamento(mp_payment_id, status, fallback_supabase):
    """Atualiza status pelo id do Mercado Pago; retorna linhas.

    Aprovado carimba ``data_pagamento``; os demais status nao
    apagam um carimbo existente. Repetir a mesma atualizacao (o
    Mercado Pago reenvia webhook) leva ao mesmo estado.
    """
    dados = {"status": status}

    def escrita():
        agora = timezone.now()
        campos = {"status": status, "atualizado_em": agora}
        if str(status or "").lower() in STATUS_APROVADO:
            campos["data_pagamento"] = agora
            dados["data_pagamento"] = agora.isoformat()
        dados["atualizado_em"] = agora.isoformat()
        return PagamentoEspelho.objects.using(ALIAS_ERP).filter(
            mp_payment_id=str(mp_payment_id)).update(**campos)

    return _escrever(
        "pagamento (status)", escrita,
        lambda: fallback_supabase(dados), idempotente=True)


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
