"""Leituras da Fase 1 pelo ORM, com fallback para o caminho anterior.

As tabelas ERP-only (``planos``, ``pagamentos``, ``notificacoes``,
``aulas_experimentais`` e ``auth_user``) migraram primeiro. Esta
etapa adiciona as leituras compartilhadas ``aluno``, ``instrutor``,
``treino``, ``exercicio`` e ``avaliacao_fisica``, antes feitas pela
API Flask ou direto no Supabase. As escritas compartilhadas tambem
ja passam pelo ORM (``aluno/escritas_orm.py``); nao ha dual-write.

Contrato de retorno: listas/dicts no mesmo formato que o PostgREST
entregava as views (FK ``aluno_id`` volta como ``aluno``, ``Decimal``
volta como numero e data/hora volta como texto ISO). Assim nenhuma
tela muda de comportamento por trocar a fonte da leitura.

Fallback: sem o alias ``erp`` configurado, a leitura usa exatamente
o caminho anterior (Supabase ou API Flask). Se o ORM estiver
configurado e falhar, a falha e registrada (so a classe do erro, sem
dado pessoal) e a leitura cai para esse caminho, que le o mesmo
banco: nunca dado velho em silencio. Se os dois falharem, a excecao
do fallback sobe para a degradacao que cada view ja tinha.
"""

import logging
from datetime import date, datetime, time
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connections

from ..core import tenant
from ...models_espelho import (
    AlunoEspelho,
    AulaExperimentalEspelho,
    AvaliacaoFisicaEspelho,
    ExercicioEspelho,
    InstrutorEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    PlanoEspelho,
    TreinoEspelho,
)

logger = logging.getLogger(__name__)

ALIAS_ERP = "erp"


def orm_configurado():
    """True somente com flag ligada e alias presente nas conexoes."""
    return bool(getattr(settings, "ERP_ORM_CONFIGURADO", False)) and (
        ALIAS_ERP in connections
    )


def _normalizar_linha(linha, contexto=None):
    """Dict do ORM no formato que as views recebiam do PostgREST."""
    normalizada = {}
    for chave, valor in dict(linha).items():
        # FK do model espelho volta com o nome da coluna que as
        # telas e a API Flask ja usavam (inclusive maiusculas).
        chave = {
            "aluno_id": "aluno",
            "cod_instrutor_id": (
                "Cod_instrutor" if contexto == "aluno" else "cod_instrutor"),
            "cod_plano_id": "Cod_plano",
            "id_auth_id": "ID_auth",
            "id_auth": "ID_auth",
            "cod_aluno_id": "cod_aluno",
            "cod_treino_id": "cod_treino",
        }.get(chave, chave)
        if isinstance(valor, Decimal):
            valor = float(valor)
        elif isinstance(valor, (datetime, date, time)):
            valor = valor.isoformat()
        normalizada[chave] = valor
    return normalizada


def _normalizar(linhas, contexto=None):
    return [_normalizar_linha(linha, contexto) for linha in linhas]


_coluna_tenant_cache = {}


def coluna_tenant_existe():
    """True se a migration 0006 ja criou academia_id no dominio.

    Antes dela, o ORM nao pode filtrar/carimbar a coluna (o banco
    recusaria a consulta) e o isolamento ainda nao esta ativo no
    banco: a tela segue como antes ate aplicar a 0006. Cache por
    processo; reiniciar o servidor apos aplicar a migration.
    """
    if not orm_configurado():
        return True
    if "existe" not in _coluna_tenant_cache:
        try:
            conexao = connections[ALIAS_ERP]
            with conexao.cursor() as cursor:
                colunas = {
                    campo.name for campo in
                    conexao.introspection.get_table_description(
                        cursor, "aluno")}
            _coluna_tenant_cache["existe"] = "academia_id" in colunas
        except Exception:
            _coluna_tenant_cache["existe"] = False
    return _coluna_tenant_cache["existe"]


def _filtrar_tenant(query):
    """Restringe a consulta ORM ao tenant da requisicao (B01)."""
    if tenant.ativo() and coluna_tenant_existe():
        return query.filter(academia_id=tenant.academia_id())
    return query


def _filtrar_resultado_fallback(resultado):
    """Pos-filtro do fallback: nunca vaza outra academia (B05)."""
    if not tenant.ativo():
        return resultado
    if isinstance(resultado, dict):
        if resultado and not tenant.linha_do_tenant(resultado):
            return {}
        return resultado
    if isinstance(resultado, tuple) and len(resultado) == 2 and isinstance(resultado[0], list):
        linhas = tenant.filtrar_linhas(resultado[0])
        if len(linhas) == len(resultado[0]):
            return resultado
        nao_lidas = sum(1 for linha in linhas if not linha.get("lida"))
        return linhas, nao_lidas
    if isinstance(resultado, list):
        if resultado and all(isinstance(i, dict) for i in resultado):
            return tenant.filtrar_linhas(resultado)
        if resultado and tenant.academia_id() is not None:
            return []
    return resultado


def _ler(descricao, consulta_orm, fallback_supabase):
    """Le pelo ORM quando configurado; senao, pelo caminho atual."""
    if not orm_configurado():
        return _filtrar_resultado_fallback(fallback_supabase())
    try:
        return consulta_orm()
    except Exception as erro:
        logger.warning(
            "Leitura ORM de %s falhou (%s); usando fallback anterior",
            descricao,
            type(erro).__name__,
        )
        return _filtrar_resultado_fallback(fallback_supabase())


def planos(fallback_supabase):
    """Todos os planos, na ordem de id (como o select atual)."""
    return _ler(
        "planos",
        lambda: _normalizar(
            _filtrar_tenant(PlanoEspelho.objects.using(ALIAS_ERP)).order_by("id").values()
        ),
        fallback_supabase,
    )


def plano_por_id(cod_plano, fallback_supabase):
    """Um plano pelo id, ou dict vazio quando nao existe."""
    def consulta():
        linhas = _normalizar(
            _filtrar_tenant(PlanoEspelho.objects.using(ALIAS_ERP))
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
            _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
            .order_by("-criado_em", "-id")
            .values("aluno_id", "valor", "status", "criado_em", "academia_id")
        ),
        fallback_supabase,
    )


def pagamentos_do_aluno(cod_aluno, fallback_supabase):
    """Pagamentos de um aluno, recentes primeiro."""
    return _ler(
        "pagamentos do aluno",
        lambda: _normalizar(
            _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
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
            _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
            .order_by("-criado_em", "-id")
            .values()[:limite]
        ),
        fallback_supabase,
    )


def pagamento_por_mp_payment_id(mp_payment_id, fallback_supabase):
    """Um pagamento pelo id do Mercado Pago, ou dict vazio."""
    def consulta():
        linhas = _normalizar(
            _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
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
        query = _filtrar_tenant(AulaExperimentalEspelho.objects.using(ALIAS_ERP))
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
        query = _filtrar_tenant(NotificacaoEspelho.objects.using(ALIAS_ERP)).filter(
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


# --- Leituras compartilhadas (antes API Flask/Supabase direto) ------
# O fallback de cada funcao reproduz o caminho anterior na view. Com
# ORM configurado, nenhuma destas leituras acorda a API Flask no
# Render; sem ORM ou em erro, o comportamento antigo permanece.

_MODELOS_COMPARTILHADOS = {
    "aluno": (AlunoEspelho, "cod_aluno"),
    "instrutor": (InstrutorEspelho, "cod_instrutor"),
    "treino": (TreinoEspelho, "cod_treino"),
    "exercicio": (ExercicioEspelho, "cod_exercicio"),
    "avaliacao_fisica": (AvaliacaoFisicaEspelho, "id"),
    "planos": (PlanoEspelho, "id"),
}

# Nome da coluna nas telas/API -> campo de filtro do model espelho.
_CAMPOS_FILTRO = {
    ("aluno", "Cod_instrutor"): "cod_instrutor_id",
    ("aluno", "Cod_plano"): "cod_plano_id",
    ("aluno", "ID_auth"): "id_auth",
    ("instrutor", "ID_auth"): "id_auth_id",
    ("treino", "cod_aluno"): "cod_aluno_id",
    ("treino", "cod_instrutor"): "cod_instrutor_id",
    ("exercicio", "cod_treino"): "cod_treino_id",
    ("avaliacao_fisica", "cod_aluno"): "cod_aluno_id",
    ("avaliacao_fisica", "cod_instrutor"): "cod_instrutor_id",
}


def _campo_filtro(tabela, coluna):
    return _CAMPOS_FILTRO.get((tabela, coluna), coluna)


def _consultar(tabela, filtros=None, ordem=None, limite=None, campos=None):
    modelo, pk = _MODELOS_COMPARTILHADOS[tabela]
    query = _filtrar_tenant(modelo.objects.using(ALIAS_ERP))
    if filtros:
        query = query.filter(**filtros)
    query = query.order_by(*(ordem or (pk,)))
    linhas = query.values(*campos) if campos else query.values()
    if limite is not None:
        linhas = linhas[:limite]
    return _normalizar(linhas, contexto=tabela)


def alunos(fallback):
    """Todos os alunos (admin/graficos/relatorio), ordem de codigo."""
    return _ler("alunos", lambda: _consultar("aluno"), fallback)


def instrutores(fallback):
    """Todos os instrutores, ja com email/status reais da tabela."""
    return _ler("instrutores", lambda: _consultar("instrutor"), fallback)


def aluno_por_id(cod_aluno, fallback):
    """Um aluno pelo codigo, ou dict vazio."""
    def consulta():
        linhas = _consultar(
            "aluno", {"cod_aluno": cod_aluno}, limite=1)
        return linhas[0] if linhas else {}

    return _ler("aluno por id", consulta, fallback)


def alunos_do_instrutor(cod_instrutor, fallback):
    """So os alunos vinculados ao instrutor informado pela sessao."""
    return _ler(
        "alunos do instrutor",
        lambda: _consultar(
            "aluno", {"cod_instrutor_id": cod_instrutor}),
        fallback,
    )


def linha_compartilhada(tabela, coluna, codigo, fallback):
    """Uma linha de tabela compartilhada (ou planos), ou dict vazio."""
    if codigo is None or tabela not in _MODELOS_COMPARTILHADOS:
        return fallback()
    campo = _campo_filtro(tabela, coluna)

    def consulta():
        linhas = _consultar(tabela, {campo: codigo}, limite=1)
        return linhas[0] if linhas else {}

    return _ler(f"{tabela} por {coluna}", consulta, fallback)


def linhas_compartilhadas_por_ids(tabela, coluna, ids, fallback):
    """Mapa {codigo: linha} para completar campos nas telas."""
    ids = [i for i in dict.fromkeys(ids or []) if i is not None]
    if not ids:
        return {}
    if tabela not in _MODELOS_COMPARTILHADOS:
        return fallback()
    campo = _campo_filtro(tabela, coluna)

    def consulta():
        linhas = _consultar(tabela, {f"{campo}__in": ids})
        return {linha.get(coluna): linha for linha in linhas}

    return _ler(f"{tabela} por ids", consulta, fallback)


def codigos_alunos_do_plano(cod_plano, fallback, limite=500):
    """Codigos dos alunos de um plano, para notificar a edicao."""
    def consulta():
        linhas = _consultar(
            "aluno", {"cod_plano_id": cod_plano},
            limite=limite, campos=("cod_aluno",))
        return [linha["cod_aluno"] for linha in linhas]

    return _ler("alunos do plano", consulta, fallback)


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


def treinos_do_aluno(cod_aluno, fallback):
    """Linhas de treino do aluno, recentes primeiro."""
    return _ler(
        "treinos do aluno",
        lambda: _consultar(
            "treino", {"cod_aluno_id": cod_aluno},
            ordem=("-data_inicio", "-cod_treino")),
        fallback,
    )


def exercicios_dos_treinos(cod_treinos, fallback):
    """Exercicios dos treinos informados, ordem de codigo."""
    cod_treinos = [c for c in dict.fromkeys(cod_treinos or [])
                   if c is not None]
    if not cod_treinos:
        return []
    return _ler(
        "exercicios dos treinos",
        lambda: _consultar(
            "exercicio", {"cod_treino_id__in": cod_treinos}),
        fallback,
    )


def treinos_do_aluno_com_exercicios(cod_aluno, fallback):
    """Formato da antiga rota /detalhes/treino/aluno/<id>.

    Lista de {"treino": {..., "exercicios": [...]}}; aluno sem
    treino devolve lista vazia, nunca erro.
    """
    def consulta():
        treinos = _consultar(
            "treino", {"cod_aluno_id": cod_aluno},
            ordem=("-data_inicio", "-cod_treino"))
        exercicios = _consultar(
            "exercicio",
            {"cod_treino_id__in": [t["cod_treino"] for t in treinos]},
        ) if treinos else []
        por_treino = {}
        for exercicio in exercicios:
            por_treino.setdefault(
                exercicio.get("cod_treino"), []).append(exercicio)
        return [
            {"treino": {**treino,
                        "exercicios": por_treino.get(
                            treino["cod_treino"], [])}}
            for treino in treinos
        ]

    return _ler("treinos com exercicios", consulta, fallback)


def avaliacoes_do_aluno(cod_aluno, fallback):
    """Avaliacoes do aluno, recentes primeiro."""
    return _ler(
        "avaliacoes do aluno",
        lambda: _consultar(
            "avaliacao_fisica", {"cod_aluno_id": cod_aluno},
            ordem=("-data_avaliacao", "-id")),
        fallback,
    )


def avaliacoes_cod_instrutor(fallback):
    """cod_instrutor de todas as avaliacoes (carga no admin).

    Sem o teto de 1000 do select anterior: a contagem por instrutor
    nao pode subcontar em silencio quando a tabela crescer.
    """
    return _ler(
        "avaliacoes por instrutor",
        lambda: _consultar(
            "avaliacao_fisica", campos=("cod_instrutor_id",)),
        fallback,
    )


def treinos_do_instrutor(cod_instrutor, fallback):
    """Resumo dos treinos do instrutor (contador/grafico/ultimos)."""
    return _ler(
        "treinos do instrutor",
        lambda: _consultar(
            "treino", {"cod_instrutor_id": cod_instrutor},
            ordem=("-data_inicio", "-cod_treino"),
            campos=("cod_treino", "tipo_treino", "data_inicio",
                    "cod_aluno_id", "criado_em")),
        fallback,
    )


def avaliacoes_do_instrutor(cod_instrutor, fallback):
    """Resumo das avaliacoes do instrutor, recentes primeiro."""
    return _ler(
        "avaliacoes do instrutor",
        lambda: _consultar(
            "avaliacao_fisica", {"cod_instrutor_id": cod_instrutor},
            ordem=("-data_avaliacao", "-id"),
            campos=("id", "data_avaliacao", "cod_aluno_id")),
        fallback,
    )


def ultimos_treinos_dos_alunos(cod_alunos, fallback):
    """Treinos dos alunos informados, recentes primeiro."""
    cod_alunos = [c for c in dict.fromkeys(cod_alunos or [])
                  if c is not None]
    if not cod_alunos:
        return []
    return _ler(
        "ultimos treinos dos alunos",
        lambda: _consultar(
            "treino", {"cod_aluno_id__in": cod_alunos},
            ordem=("-data_inicio", "-cod_treino"),
            campos=("cod_aluno_id", "data_inicio", "tipo_treino")),
        fallback,
    )


def exercicio_por_id(cod_exercicio, fallback):
    """Um exercicio pelo codigo, ou dict vazio."""
    return linha_compartilhada(
        "exercicio", "cod_exercicio", cod_exercicio, fallback)


def exercicios_do_treino(cod_treino, fallback):
    """Exercicios de um treino (sincronizacao de conclusao/PDF)."""
    return exercicios_dos_treinos([cod_treino], fallback)


def contagem_treinos_instrutor(cod_instrutor, fallback):
    return _ler(
        "contagem de treinos do instrutor",
        lambda: _filtrar_tenant(TreinoEspelho.objects.using(ALIAS_ERP))
        .filter(cod_instrutor_id=cod_instrutor).count(),
        fallback,
    )


def contagem_avaliacoes_instrutor(cod_instrutor, fallback):
    return _ler(
        "contagem de avaliacoes do instrutor",
        lambda: _filtrar_tenant(AvaliacaoFisicaEspelho.objects.using(ALIAS_ERP))
        .filter(cod_instrutor_id=cod_instrutor).count(),
        fallback,
    )
