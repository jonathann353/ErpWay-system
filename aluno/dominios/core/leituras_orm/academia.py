"""Leituras ORM da academia: planos, alunos, instrutores."""

from ....models_espelho import (
    AulaExperimentalEspelho, PlanoEspelho,
)
from .base import (
    ALIAS_ERP, _MODELOS_COMPARTILHADOS, _campo_filtro, _consultar, _filtrar_tenant,
    _ler, _normalizar, _valores,
)

def planos(fallback_supabase):
    """Todos os planos, na ordem de id (como o select atual)."""
    return _ler(
        "planos",
        lambda: _normalizar(
            _valores(_filtrar_tenant(
                PlanoEspelho.objects.using(ALIAS_ERP)).order_by("id"),
                PlanoEspelho)
        ),
        fallback_supabase,
    )


def plano_por_id(cod_plano, fallback_supabase):
    """Um plano pelo id, ou dict vazio quando nao existe."""
    def consulta():
        linhas = _normalizar(
            _valores(
                _filtrar_tenant(PlanoEspelho.objects.using(ALIAS_ERP))
                .filter(id=cod_plano), PlanoEspelho)[:1]
        )
        return linhas[0] if linhas else {}

    return _ler("plano por id", consulta, fallback_supabase)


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
        return _normalizar(_valores(query, AulaExperimentalEspelho)[:limite])

    return _ler("aulas experimentais", consulta, fallback_supabase)


def aula_experimental_por_id(aula_id, fallback_supabase):
    """Uma aula experimental pelo id, no tenant da sessao."""
    def consulta():
        linhas = _normalizar(_valores(
            _filtrar_tenant(
                AulaExperimentalEspelho.objects.using(ALIAS_ERP))
            .filter(id=aula_id), AulaExperimentalEspelho)[:1])
        return linhas[0] if linhas else {}

    return _ler("aula experimental por id", consulta,
                fallback_supabase)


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
