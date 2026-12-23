"""Base da importacao: constantes, erro e disponibilidade das tabelas."""


import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import DatabaseError, connections, transaction
from django.db.models import FloatField
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.text import slugify

from ....models_espelho import (
    AlunoEspelho,
    AvaliacaoFisicaEspelho,
    InstrutorEspelho,
    PagamentoEspelho,
    PlanoEspelho,
    TreinoEspelho,
)
from ....models_plataforma import (
    AuditoriaPlataforma,
    ConferenciaCadastro,
    ItemImportacao,
    LoteImportacao,
)

TAMANHO_MAXIMO = 2 * 1024 * 1024
LINHAS_MAXIMAS = 5000
TABELAS_IMPORTACAO = (
    "plataforma_lote_importacao",
    "plataforma_item_importacao",
    "plataforma_conferencia_cadastro",
)

COLUNAS = (
    "tipo", "codigo_origem", "nome", "sobrenome", "email",
    "telefone", "documento", "data_nascimento", "sexo", "status",
    "plano", "instrutor", "valor_mensal", "matricula",
    "duracao_meses", "proximo_vencimento", "divida_aberta",
    "num_confef", "funcao", "data_admissao", "observacoes",
)

_ALIASES = {
    "cpf": "documento",
    "documento_cpf": "documento",
    "mensalidade": "valor_mensal",
    "valor": "valor_mensal",
    "vencimento": "proximo_vencimento",
    "dia_vencimento": "proximo_vencimento",
    "divida": "divida_aberta",
    "codigo": "codigo_origem",
    "id_origem": "codigo_origem",
    "confef": "num_confef",
    "cref": "num_confef",
    "nascimento": "data_nascimento",
    "admissao": "data_admissao",
    "plano_nome": "plano",
    "instrutor_nome": "instrutor",
}

_TIPOS = {
    "instrutor": "instrutor", "instrutores": "instrutor",
    "plano": "plano", "planos": "plano",
    "aluno": "aluno", "alunos": "aluno",
}

STATUS_ATIVO = {"ativo", "ativa", "true", "t", "1", "sim", "s"}
STATUS_INATIVO = {"inativo", "inativa", "false", "f", "0", "nao", "n"}



class ErroImportacao(ValueError):
    """Recusa explicada da importacao (nada gravado)."""

def alias():
    return "erp" if "erp" in settings.DATABASES else "default"

def tabelas_disponiveis():
    """True somente com as tabelas da migration 0008 aplicadas."""
    try:
        conexao = connections[alias()]
        with conexao.cursor() as cursor:
            tabelas = set(
                conexao.introspection.table_names(cursor))
    except DatabaseError:
        return False
    return all(t in tabelas for t in TABELAS_IMPORTACAO)

def _sem_acento(texto):
    return "".join(
        c for c in unicodedata.normalize("NFKD", str(texto or ""))
        if not unicodedata.combining(c))

def _chave(texto):
    return re.sub(r"[^a-z0-9]+", "_",
                  _sem_acento(texto).strip().lower()).strip("_")

def _texto(valor):
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    texto = str(valor).strip()
    return "" if texto.lower() in ("none", "null", "nan") else texto

def _digitos(valor):
    return re.sub(r"\D", "", _texto(valor))

__all__ = ['csv', 'hashlib', 'io', 're', 'unicodedata', 'date', 'timedelta', 'Decimal', 'InvalidOperation', 'settings', 'DatabaseError', 'connections', 'transaction', 'FloatField', 'Cast', 'timezone', 'slugify', 'AlunoEspelho', 'AvaliacaoFisicaEspelho', 'InstrutorEspelho', 'PagamentoEspelho', 'PlanoEspelho', 'TreinoEspelho', 'AuditoriaPlataforma', 'ConferenciaCadastro', 'ItemImportacao', 'LoteImportacao', 'TAMANHO_MAXIMO', 'LINHAS_MAXIMAS', 'TABELAS_IMPORTACAO', 'COLUNAS', '_ALIASES', '_TIPOS', 'STATUS_ATIVO', 'STATUS_INATIVO']
