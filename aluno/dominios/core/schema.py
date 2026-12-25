"""Detecção honesta de tabelas pós-migration.

Consulta só os nomes pedidos (nunca o catálogo inteiro) e separa
três estados: tabelas presentes, tabelas realmente ausentes e
falha transitória/desconhecida de leitura. Falha de conexão nunca
pode ser apresentada como "migration não aplicada": quem chama
decide entre degradar (ausente) e responder 503/retry
(transitório).
"""

import logging
import random
import time

from django.db import DatabaseError, InterfaceError, OperationalError, connections

logger = logging.getLogger(__name__)

DISPONIVEL = "disponivel"
AUSENTE = "ausente"
TRANSITORIO = "transitorio"


def _consultar(alias_banco, nomes):
    conexao = connections[alias_banco]
    marcadores = ", ".join(["%s"] * len(nomes))
    if conexao.vendor == "postgresql":
        sql = (
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema() "
            f"AND table_name IN ({marcadores})"
        )
    elif conexao.vendor == "sqlite":
        sql = (
            "SELECT name FROM sqlite_master "
            f"WHERE type = 'table' AND name IN ({marcadores})"
        )
    else:
        with conexao.cursor() as cursor:
            tabelas = set(conexao.introspection.table_names(cursor))
        return tabelas.intersection(nomes)
    with conexao.cursor() as cursor:
        cursor.execute(sql, list(nomes))
        return {linha[0] for linha in cursor.fetchall()}


def estado_tabelas(alias_banco, nomes):
    """DISPONIVEL, AUSENTE ou TRANSITORIO para o conjunto pedido.

    Leitura idempotente: falha transitória de conexão ganha retry
    curto fechando a conexão quebrada. Só uma consulta que responde
    pode declarar tabela ausente; qualquer erro restante é estado
    desconhecido (TRANSITORIO), nunca ausência inventada.
    """
    nomes = tuple(dict.fromkeys(nomes))
    if not nomes:
        return DISPONIVEL
    if alias_banco not in connections:
        return TRANSITORIO
    ultimo_erro = None
    for tentativa in range(3):
        try:
            encontradas = _consultar(alias_banco, nomes)
        except (OperationalError, InterfaceError) as erro:
            ultimo_erro = erro
            try:
                connections[alias_banco].close()
            except Exception:
                pass
            if tentativa < 2:
                time.sleep(
                    0.05 * (tentativa + 1) + random.uniform(0, 0.05))
            continue
        except DatabaseError as erro:
            ultimo_erro = erro
            break
        return DISPONIVEL if len(encontradas) == len(nomes) else AUSENTE
    logger.warning(
        "Detecção de tabelas %s inconclusiva (%s); tratando como "
        "transitório, não como migration ausente",
        ", ".join(nomes), type(ultimo_erro).__name__)
    return TRANSITORIO


def tabelas_disponiveis(alias_banco, nomes):
    """True somente com presença confirmada das tabelas."""
    return estado_tabelas(alias_banco, nomes) == DISPONIVEL


def _consultar_colunas(alias_banco, tabela, nomes):
    conexao = connections[alias_banco]
    marcadores = ", ".join(["%s"] * len(nomes))
    if conexao.vendor == "postgresql":
        sql = (
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = %s "
            f"AND column_name IN ({marcadores})"
        )
        parametros = [tabela, *nomes]
    elif conexao.vendor == "sqlite":
        sql = f"PRAGMA table_info({tabela})"
        parametros = []
    else:
        with conexao.cursor() as cursor:
            descricao = conexao.introspection.get_table_description(
                cursor, tabela)
        return {campo.name for campo in descricao}.intersection(nomes)
    with conexao.cursor() as cursor:
        cursor.execute(sql, parametros)
        if conexao.vendor == "sqlite":
            return {linha[1] for linha in cursor.fetchall()
                    if linha[1] in nomes}
        return {linha[0] for linha in cursor.fetchall()}


def estado_colunas(alias_banco, tabela, nomes):
    """DISPONIVEL, AUSENTE ou TRANSITORIO para colunas de uma tabela.

    Mesmo contrato de ``estado_tabelas``: so uma consulta que
    responde pode declarar coluna ausente. Falha transitória de
    introspecção nunca vira "sem coluna" (H01: isso desligava o
    filtro de academia até reiniciar o processo).
    """
    nomes = tuple(dict.fromkeys(nomes))
    if not nomes:
        return DISPONIVEL
    if alias_banco not in connections:
        return TRANSITORIO
    ultimo_erro = None
    for tentativa in range(3):
        try:
            encontradas = _consultar_colunas(alias_banco, tabela, nomes)
        except (OperationalError, InterfaceError) as erro:
            ultimo_erro = erro
            try:
                connections[alias_banco].close()
            except Exception:
                pass
            if tentativa < 2:
                time.sleep(
                    0.05 * (tentativa + 1) + random.uniform(0, 0.05))
            continue
        except DatabaseError as erro:
            ultimo_erro = erro
            break
        return DISPONIVEL if len(encontradas) == len(nomes) else AUSENTE
    logger.warning(
        "Detecção de colunas %s.%s inconclusiva (%s); tratando "
        "como transitório, não como coluna ausente",
        tabela, ", ".join(nomes), type(ultimo_erro).__name__)
    return TRANSITORIO
