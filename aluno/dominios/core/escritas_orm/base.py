"""Base das escritas ORM: conexao, fallback sem duplicar e tenant."""


import logging
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import (
    IntegrityError, InterfaceError, OperationalError, connections)
from django.utils import timezone
from django.utils.text import slugify

from ...pagamentos import pix as pix_mod
from .. import tenant
from ..leituras_orm import (
    ALIAS_ERP, _filtrar_tenant, coluna_sobrenome_instrutor_existe,
    coluna_dia_vencimento_aluno_existe,
    coluna_tenant_existe, orm_configurado)
from ....models_espelho import (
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

STATUS_APROVADO = pix_mod.STATUS_APROVADO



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
    if not coluna_tenant_existe():
        # Pre-0006: o insert ORM pediria academia_id/codigo_origem/
        # lote_importacao_id, colunas que ainda nao existem. A
        # escrita segue pelo caminho legado (Supabase), como antes
        # da Fase 1; o isolamento ativa ao aplicar a 0006.
        return fallback_supabase()
    if not _conexao_disponivel():
        return fallback_supabase()
    try:
        return escrita_orm()
    except (OperationalError, InterfaceError) as erro:
        # Fallback so em falha transitória de conexão (H02).
        # Erro de tenant/permissao, integridade ou schema propaga:
        # repetir no Supabase com chave secreta contornaria a
        # recusa do ORM e poderia atingir outra academia.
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
        # (Erros nao transitórios nem chegam aqui: propagam
        # direto do except acima sem chamar o fallback.)
        logger.warning(
            "Escrita ORM de %s falhou (%s); sem fallback para nao "
            "duplicar",
            descricao,
            type(erro).__name__,
        )
        raise

def _carimbar(dados):
    """Grava academia_id do escopo no payload (B01).

    Sem escopo ativo nao mexe; com escopo, o tenant do servidor
    vence qualquer valor vindo do formulario. Antes da migration
    0006 a coluna nao existe: nao carimba para nao quebrar a
    escrita atual (isolamento ativa ao aplicar a 0006).
    """
    if coluna_tenant_existe():
        if tenant.ativo():
            dados["academia_id"] = tenant.academia_id()
    else:
        # Payload do fallback nao pode levar coluna que o banco
        # pre-0006 ainda nao tem, nem com valor nulo.
        for campo in ("academia_id", "codigo_origem",
                      "lote_importacao_id"):
            dados.pop(campo, None)
    return dados

def _exigir_tenant(modelo, pk_campo, codigo, rotulo):
    """Relacao cruzada recusada: registro precisa ser do tenant."""
    if not tenant.ativo() or not coluna_tenant_existe() or codigo is None:
        return
    existe = _filtrar_tenant(
        modelo.objects.using(ALIAS_ERP)).filter(
        **{pk_campo: codigo}).exists()
    if not existe:
        raise ValueError(f"{rotulo} fora da academia da sessao")

def _decimal(valor):
    return Decimal(str(valor))

def _texto(valor):
    return str(valor).strip() if valor is not None else ""

def _opcional(valor):
    texto = _texto(valor)
    return texto or None

def _inteiro(valor):
    try:
        return int(valor) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None

__all__ = ['logging', 'Decimal', 'get_user_model', 'IntegrityError', 'connections', 'timezone', 'slugify', 'pix_mod', 'tenant', 'ALIAS_ERP', '_filtrar_tenant', 'coluna_tenant_existe', 'orm_configurado', 'AlunoEspelho', 'AulaExperimentalEspelho', 'AvaliacaoFisicaEspelho', 'ExercicioEspelho', 'InstrutorEspelho', 'NotificacaoEspelho', 'PagamentoEspelho', 'PlanoEspelho', 'TreinoEspelho', 'logger', 'STATUS_APROVADO', 'coluna_sobrenome_instrutor_existe', 'coluna_dia_vencimento_aluno_existe']
