"""Leituras ORM: base (normalizacao, tenant, fallback).

Contrato: listas/dicts no formato PostgREST; sem alias erp,
caminho anterior; ORM falhando registra so a classe do erro
e cai para o fallback do mesmo banco (nunca dado velho).
"""

import logging
import random
import time as _time
from datetime import date, datetime, time
from decimal import Decimal

from django.conf import settings
from django.db import InterfaceError, OperationalError, connections

from .. import tenant
from ....models_espelho import (
    AlunoEspelho, AulaExperimentalEspelho,
    AvaliacaoFisicaEspelho, ExercicioEspelho,
    InstrutorEspelho, PlanoEspelho, TreinoEspelho,
)

logger = logging.getLogger(__name__)

ALIAS_ERP = "erp"
_coluna_tenant_cache = {}
_coluna_sobrenome_cache = {}
_coluna_validade_cache = {}
_coluna_conversao_aula_cache = {}

# Colunas da migration 0012 (funil da aula experimental).
CAMPOS_CONVERSAO_AULA = (
    "cod_aluno_convertido", "presenca_registrada_em",
    "presenca_registrada_por", "convertida_em")

_MODELOS_COMPARTILHADOS = {
    "aluno": (AlunoEspelho, "cod_aluno"),
    "instrutor": (InstrutorEspelho, "cod_instrutor"),
    "treino": (TreinoEspelho, "cod_treino"),
    "exercicio": (ExercicioEspelho, "cod_exercicio"),
    "avaliacao_fisica": (AvaliacaoFisicaEspelho, "id"),
    "planos": (PlanoEspelho, "id"),
}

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
        # telas ja usavam (inclusive maiusculas).
        # values() com o nome do campo FK devolve "cod_instrutor"
        # e "cod_plano" (sem "_id"); a tabela aluno e as telas
        # usam Cod_instrutor/Cod_plano. Sem esta traducao o
        # vinculo sumia no admin/instrutor e so aparecia no aluno,
        # que lia os dois formatos.
        if contexto == "aluno" and chave in (
                "cod_instrutor", "cod_instrutor_id"):
            chave = "Cod_instrutor"
        elif contexto == "aluno" and chave in (
                "cod_plano", "cod_plano_id"):
            chave = "Cod_plano"
        else:
            chave = {
                "aluno_id": "aluno",
                "cod_instrutor_id": "cod_instrutor",
                "cod_plano_id": "Cod_plano",
                "id_auth_id": "ID_auth",
                "id_auth": "ID_auth",
                "cod_aluno_id": "cod_aluno",
                "cod_treino_id": "cod_treino",
            }.get(chave, chave)
        if chave in ("Cod_instrutor", "Cod_plano", "cod_instrutor",
                     "cod_aluno", "cod_treino", "ID_auth") \
                and isinstance(valor, str) \
                and valor.strip().isdigit():
            valor = int(valor.strip())
        if isinstance(valor, Decimal):
            valor = float(valor)
        elif isinstance(valor, (datetime, date, time)):
            valor = valor.isoformat()
        normalizada[chave] = valor
    # Banco pre-0006 nao tem a coluna: legado e None, nao inventado.
    normalizada.setdefault("academia_id", None)
    if "nome" in normalizada:
        # Nome de exibicao unico, sem duplicar sobrenome que ja
        # esta no nome; nome/sobrenome crus seguem para edicao.
        from ..base import nome_completo
        normalizada.setdefault("sobrenome", None)
        normalizada["nome_completo"] = nome_completo(
            normalizada.get("nome"), normalizada.get("sobrenome"))
    return normalizada


def _normalizar(linhas, contexto=None):
    return [_normalizar_linha(linha, contexto) for linha in linhas]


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


def coluna_sobrenome_instrutor_existe():
    """True se a migration 0010 ja criou instrutor.sobrenome.

    Antes dela, leitura nao seleciona a coluna e escrita de
    sobrenome e recusada com aviso, nunca perdida em silencio.
    Cache por processo; reiniciar apos aplicar a migration.
    Sem ORM configurado nao da para conferir: assume que existe
    (mesmo contrato de coluna_tenant_existe).
    """
    if not orm_configurado():
        return True
    if "existe" not in _coluna_sobrenome_cache:
        try:
            conexao = connections[ALIAS_ERP]
            with conexao.cursor() as cursor:
                colunas = {
                    campo.name for campo in
                    conexao.introspection.get_table_description(
                        cursor, "instrutor")}
            _coluna_sobrenome_cache["existe"] = \
                "sobrenome" in colunas
        except Exception:
            _coluna_sobrenome_cache["existe"] = False
    return _coluna_sobrenome_cache["existe"]


def coluna_validade_avaliacao_existe():
    """True se a migration 0011 ja criou avaliacao_fisica.validade_ate.

    Antes dela, leitura nao seleciona a coluna e salvar avaliacao
    com validade e recusado com aviso. Mesmo contrato das outras
    colunas pos-migration.
    """
    if not orm_configurado():
        return True
    if "existe" not in _coluna_validade_cache:
        try:
            conexao = connections[ALIAS_ERP]
            with conexao.cursor() as cursor:
                colunas = {
                    campo.name for campo in
                    conexao.introspection.get_table_description(
                        cursor, "avaliacao_fisica")}
            _coluna_validade_cache["existe"] = \
                "validade_ate" in colunas
        except Exception:
            _coluna_validade_cache["existe"] = False
    return _coluna_validade_cache["existe"]


def coluna_conversao_aula_existe():
    """True se a migration 0012 ja criou o vinculo aula->aluno.

    Antes dela, leitura nao seleciona as colunas do funil,
    presenca/falta funciona pela coluna status e a conversao
    e recusada com aviso. Mesmo contrato das outras colunas
    pos-migration.
    """
    if not orm_configurado():
        return True
    if "existe" not in _coluna_conversao_aula_cache:
        try:
            conexao = connections[ALIAS_ERP]
            with conexao.cursor() as cursor:
                colunas = {
                    campo.name for campo in
                    conexao.introspection.get_table_description(
                        cursor, "aulas_experimentais")}
            _coluna_conversao_aula_cache["existe"] = \
                "cod_aluno_convertido" in colunas
        except Exception:
            _coluna_conversao_aula_cache["existe"] = False
    return _coluna_conversao_aula_cache["existe"]


def marcar_sobrenome_instrutor_ausente(registro):
    """Pre-0010: sobrenome=None sem disparar o lazy load do defer.

    defer("sobrenome") so adia a coluna: acessar registro.sobrenome
    (template do completar cadastro, fila) faz o Django buscar a
    coluna que ainda nao existe e derruba a tela com
    ProgrammingError. Marcar None no __dict__ fecha esse caminho.
    """
    if registro is not None and \
            not coluna_sobrenome_instrutor_existe():
        registro.__dict__["sobrenome"] = None
    return registro


# Colunas que so nascem na migration 0006. Antes dela, selecionar
# qualquer uma derruba a leitura ORM (ProgrammingError) e a tela
# cai para o fallback; a leitura tem que pedir so o que existe.
_CAMPOS_PRE_0006 = ("academia_id", "codigo_origem",
                    "lote_importacao_id")


def _valores(query, modelo, campos=None):
    """query.values() sem as colunas da 0006 enquanto ela falta.

    Sem ``campos``, pede todos os campos do model espelho menos
    os pre-0006; com ``campos``, remove os pre-0006 da lista. A
    linha normalizada ganha ``academia_id=None`` (legado), nunca
    um valor inventado.
    """
    if campos is None:
        campos = [campo.name for campo in modelo._meta.fields]
    if not coluna_tenant_existe():
        campos = [c for c in campos if c not in _CAMPOS_PRE_0006]
    if modelo is InstrutorEspelho and \
            not coluna_sobrenome_instrutor_existe():
        campos = [c for c in campos if c != "sobrenome"]
    if modelo is AvaliacaoFisicaEspelho and \
            not coluna_validade_avaliacao_existe():
        campos = [c for c in campos if c != "validade_ate"]
    if modelo is AulaExperimentalEspelho and \
            not coluna_conversao_aula_existe():
        campos = [c for c in campos
                  if c not in CAMPOS_CONVERSAO_AULA]
    return query.values(*campos)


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
    """Le pelo ORM quando configurado; senao, pelo caminho atual.

    Falha transitória de conexão (OperationalError/InterfaceError)
    ganha retry curto com jitter: é leitura idempotente, repetir
    não duplica nada. A conexão quebrada é fechada antes de
    tentar de novo. Erro de programação/schema não repete.
    """
    if not orm_configurado():
        return _filtrar_resultado_fallback(fallback_supabase())
    ultimo_erro = None
    for tentativa in range(3):
        try:
            return consulta_orm()
        except (OperationalError, InterfaceError) as erro:
            ultimo_erro = erro
            try:
                connections[ALIAS_ERP].close()
            except Exception:
                pass
            if tentativa < 2:
                _time.sleep(0.05 * (tentativa + 1)
                           + random.uniform(0, 0.05))
        except Exception as erro:
            ultimo_erro = erro
            break
    logger.warning(
        "Leitura ORM de %s falhou (%s); usando fallback anterior",
        descricao,
        type(ultimo_erro).__name__,
    )
    return _filtrar_resultado_fallback(fallback_supabase())


def _campo_filtro(tabela, coluna):
    return _CAMPOS_FILTRO.get((tabela, coluna), coluna)


def _consultar(tabela, filtros=None, ordem=None, limite=None, campos=None):
    modelo, pk = _MODELOS_COMPARTILHADOS[tabela]
    query = _filtrar_tenant(modelo.objects.using(ALIAS_ERP))
    if filtros:
        query = query.filter(**filtros)
    query = query.order_by(*(ordem or (pk,)))
    linhas = _valores(query, modelo, campos)
    if limite is not None:
        linhas = linhas[:limite]
    return _normalizar(linhas, contexto=tabela)
