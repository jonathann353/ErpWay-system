"""Escritas ORM de treino, exercicio e avaliacao."""

from .base import *  # noqa: F401,F403
from .base import _escrever, _carimbar, _exigir_tenant, _decimal, _texto, _inteiro

def criar_treino(dados, fallback):
    """Cria treino; retorna cod_treino gerado pelo banco no ORM.

    A PK tem sequence no DDL: o sorteio no cliente que a API exigia
    nao entra no caminho ORM (risco de colisao aposentado). O
    fallback recebe os dados como estavam, incluindo um eventual
    ``cod_treino`` do cliente, porque a rota antiga o espera.
    """
    preparado = _carimbar(dict(dados))

    def escrita():
        _exigir_tenant(AlunoEspelho, "cod_aluno",
                       _inteiro(preparado["cod_aluno"]), "aluno")
        _exigir_tenant(InstrutorEspelho, "cod_instrutor",
                       _inteiro(preparado["cod_instrutor"]), "instrutor")
        treino = TreinoEspelho.objects.using(ALIAS_ERP).create(
            tipo_treino=preparado["tipo_treino"],
            cod_aluno_id=_inteiro(preparado["cod_aluno"]),
            cod_instrutor_id=_inteiro(preparado["cod_instrutor"]),
            objetivo=preparado.get("objetivo") or "",
            observacoes=preparado.get("observacoes") or "",
            data_inicio=preparado.get("data_inicio") or None,
            data_final=preparado.get("data_final") or None,
            conclusao=False,
            dia_semana=preparado.get("dia_semana"),
            criado_em=timezone.now(),
            academia_id=preparado.get("academia_id"),
        )
        return treino.cod_treino

    return _escrever(
        "treino (criacao)", escrita,
        lambda: fallback(preparado))

def criar_exercicios(exercicios, fallback):
    """Cria os exercicios de uma vez; retorna quantos foram.

    No ORM e um unico insert em lote: falha ambigua nao repete no
    fallback, para nao duplicar exercicio no treino. A view valida
    todos os itens antes, para o fallback tambem nao gravar metade
    e falhar no resto por dado invalido.
    """
    preparados = []
    for ex in exercicios:
        preparados.append(_carimbar({
            "cod_treino": _inteiro(ex.get("cod_treino")),
            "exercicio": _texto(ex.get("exercicio")),
            "serie": _inteiro(ex.get("serie")),
            "repeticao": _inteiro(ex.get("repeticao")),
            "intervalo": _texto(ex.get("intervalo")),
            "carga": (None if ex.get("carga") in (None, "")
                      else float(ex.get("carga"))),
        }))
    if not preparados:
        return 0

    def escrita():
        for item in preparados:
            _exigir_tenant(TreinoEspelho, "cod_treino",
                           item["cod_treino"], "treino")
        ExercicioEspelho.objects.using(ALIAS_ERP).bulk_create([
            ExercicioEspelho(
                cod_treino_id=item["cod_treino"],
                exercicio=item["exercicio"],
                serie=item["serie"],
                repeticao=item["repeticao"],
                intervalo=item["intervalo"],
                carga=item["carga"],
                concluido=False,
                academia_id=item.get("academia_id"),
            )
            for item in preparados
        ])
        return len(preparados)

    return _escrever(
        "exercicios (criacao)", escrita,
        lambda: fallback(preparados))

def salvar_avaliacao(dados, fallback):
    """Salva avaliacao fisica; retorna o id pelo ORM.

    ``meta`` vazia grava None (a coluna e numeric). O trigger do
    banco recalcula ``imc``; o valor enviado continua o mesmo de
    antes. Altura/peso invalidos sao barrados na view, antes da
    escrita, para nao estourar divisao por zero no trigger.
    """
    preparado = _carimbar({
        "cod_aluno": _inteiro(dados.get("cod_aluno")),
        "cod_instrutor": _inteiro(dados.get("cod_instrutor")),
        "data_avaliacao": dados.get("data_avaliacao"),
        "peso": dados.get("peso"),
        "altura": dados.get("altura"),
        "imc": dados.get("imc"),
        "meta": dados.get("meta"),
        "observacoes": dados.get("observacoes") or "",
        "validade_ate": dados.get("validade_ate") or None,
    })

    def escrita():
        _exigir_tenant(AlunoEspelho, "cod_aluno",
                       preparado["cod_aluno"], "aluno")
        _exigir_tenant(InstrutorEspelho, "cod_instrutor",
                       preparado["cod_instrutor"], "instrutor")
        campos = {}
        # Pre-0011 a coluna nao existe: nao citar no INSERT.
        from ..leituras_orm import coluna_validade_avaliacao_existe
        if coluna_validade_avaliacao_existe():
            campos["validade_ate"] = preparado.get("validade_ate")
        avaliacao = AvaliacaoFisicaEspelho.objects.using(
            ALIAS_ERP).create(
                cod_aluno_id=preparado["cod_aluno"],
                cod_instrutor_id=preparado["cod_instrutor"],
                data_avaliacao=preparado["data_avaliacao"],
                peso=_decimal(preparado["peso"]),
                altura=_decimal(preparado["altura"]),
                imc=(_decimal(preparado["imc"])
                     if preparado["imc"] is not None else None),
                meta=(_decimal(preparado["meta"])
                      if preparado["meta"] is not None else None),
                observacoes=preparado["observacoes"],
                academia_id=preparado.get("academia_id"),
                **campos,
            )
        return avaliacao.id

    return _escrever(
        "avaliacao fisica", escrita,
        lambda: fallback(preparado))

def marcar_exercicio_concluido(cod_exercicio, cod_aluno, fallback):
    """Marca exercicio concluido, so do proprio aluno.

    Conclusao e definitiva: a escrita so liga ``concluido``, nunca
    desliga, e o filtro por aluno do treino impede marcar exercicio
    alheio conhecendo o codigo. Retorna linhas alteradas (0 se ja
    estava concluido). Idempotente: fallback seguro.
    """
    def escrita():
        from django.db.models import Q

        return _filtrar_tenant(
            ExercicioEspelho.objects.using(ALIAS_ERP)).filter(
            Q(concluido=False) | Q(concluido__isnull=True),
            cod_exercicio=cod_exercicio,
            cod_treino__cod_aluno_id=cod_aluno,
        ).update(concluido=True)

    return _escrever(
        "exercicio (concluir)", escrita, fallback, idempotente=True)

def sincronizar_conclusao_treino(cod_treino, cod_aluno, conclusao,
                                 fallback):
    """Grava treino.conclusao no escopo do aluno (idempotente)."""
    def escrita():
        return _filtrar_tenant(
            TreinoEspelho.objects.using(ALIAS_ERP)).filter(
            cod_treino=cod_treino,
            cod_aluno_id=cod_aluno,
        ).update(conclusao=bool(conclusao))

    return _escrever(
        "treino (sincronizar conclusao)", escrita, fallback,
        idempotente=True)


def atualizar_exercicio(cod_exercicio, dados, fallback):
    """Edita exercicio (idempotente); tenant no filtro ORM.

    Nao mexe em ``concluido``: conclusao do aluno e definitiva
    e nao e campo de edicao do instrutor.
    """
    preparado = {
        "exercicio": _texto(dados.get("exercicio")),
        "serie": _inteiro(dados.get("serie")),
        "repeticao": _inteiro(dados.get("repeticao")),
        "intervalo": _texto(dados.get("intervalo")),
        "carga": (None if dados.get("carga") in (None, "")
                  else float(dados.get("carga"))),
    }

    def escrita():
        return _filtrar_tenant(
            ExercicioEspelho.objects.using(ALIAS_ERP)).filter(
            cod_exercicio=cod_exercicio).update(**preparado)

    return _escrever(
        "exercicio (edicao)", escrita,
        lambda: fallback(preparado), idempotente=True)
