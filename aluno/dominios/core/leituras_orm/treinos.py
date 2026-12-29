"""Leituras ORM de treinos, exercicios e avaliacoes."""

from ....models_espelho import (
    AvaliacaoFisicaEspelho, ExercicioEspelho, TreinoEspelho,
)
from .academia import linha_compartilhada
from .base import ALIAS_ERP, _consultar, _filtrar_tenant, _ler, _normalizar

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


def primeiras_avaliacoes_dos_alunos(cod_alunos, fallback):
    """Avaliacoes dos alunos, da primeira para a mais recente.

    A primeira avaliacao de cada aluno e a base fixa de altura
    e o pre-preenchimento de meta/observacoes da proxima.
    """
    cod_alunos = [c for c in dict.fromkeys(cod_alunos or [])
                  if c is not None]
    if not cod_alunos:
        return []
    return _ler(
        "primeiras avaliacoes dos alunos",
        lambda: _consultar(
            "avaliacao_fisica", {"cod_aluno_id__in": cod_alunos},
            ordem=("data_avaliacao", "id"),
            campos=("id", "cod_aluno_id", "data_avaliacao",
                    "altura", "meta", "observacoes")),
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
            "avaliacao_fisica", campos=("cod_instrutor_id", "cod_aluno_id",
                    "data_avaliacao", "validade_ate", "peso", "id")),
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
                    "data_final", "cod_aluno_id", "criado_em")),
        fallback,
    )


def avaliacoes_do_instrutor(cod_instrutor, fallback):
    """Resumo das avaliacoes do instrutor, recentes primeiro."""
    return _ler(
        "avaliacoes do instrutor",
        lambda: _consultar(
            "avaliacao_fisica", {"cod_instrutor_id": cod_instrutor},
            ordem=("-data_avaliacao", "-id"),
            campos=("id", "data_avaliacao", "validade_ate", "peso", "cod_aluno_id")),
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
            campos=("cod_treino", "cod_aluno_id", "data_inicio",
                    "data_final", "tipo_treino")),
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


def treinos_validade(fallback, cod_aluno=None, cod_instrutor=None):
    """Treinos para KPI/avisos de validade (tenant aplicado)."""
    filtros = {}
    if cod_aluno is not None:
        filtros["cod_aluno_id"] = cod_aluno
    if cod_instrutor is not None:
        filtros["cod_instrutor_id"] = cod_instrutor
    return _ler(
        "treinos validade",
        lambda: _consultar(
            "treino", filtros, ordem=("-data_inicio", "-cod_treino"),
            campos=("cod_treino", "tipo_treino", "data_inicio",
                    "data_final", "cod_aluno_id", "cod_instrutor_id",
                    "conclusao")),
        fallback,
    )


def avaliacoes_validade(fallback, cod_aluno=None, cod_instrutor=None):
    """Avaliacoes para KPI/avisos; pre-0011 sem validade_ate."""
    filtros = {}
    if cod_aluno is not None:
        filtros["cod_aluno_id"] = cod_aluno
    if cod_instrutor is not None:
        filtros["cod_instrutor_id"] = cod_instrutor
    return _ler(
        "avaliacoes validade",
        lambda: _consultar(
            "avaliacao_fisica", filtros,
            ordem=("-data_avaliacao", "-id"),
            campos=("id", "data_avaliacao", "validade_ate", "peso",
                    "cod_aluno_id", "cod_instrutor_id")),
        fallback,
    )
