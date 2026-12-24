"""Servico de notificacoes: gravar, listar e marcar lidas.

Sem request: contexto traz ator e flag; destinatario e
explicito (papel/codigo da sessao, lidos pela view).
Pagamento notifica so admin: quem decide destinatario e o
servico do dominio, nunca este modulo.
"""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from dateutil import parser

from . import escritas_orm, leituras_orm

logger = logging.getLogger(__name__)
FUSO_SP = ZoneInfo('America/Sao_Paulo')

def gravar(contexto, supabase, destinatarios, tipo, titulo,
           mensagem, entidade=None, entidade_codigo=None, ator=None):
    """Grava notificacao para cada (papel, codigo) distinto.

    Admin e destinatario unico (codigo None): todos os admins veem.
    Nunca notifica o proprio ator no mesmo papel/codigo, para nao
    gerar reload na tela de quem acabou de agir. Falha (tabela
    ausente) e registrada e ignorada: a escrita principal ja ocorreu.
    """
    if not contexto.modulo_ativo('notificacoes'):
        return 0
    papel_ator, codigo_ator, nome_ator = ator or contexto.ator
    vistos, linhas = set(), []
    for papel, codigo in destinatarios or []:
        if papel not in ('admin', 'instrutor', 'aluno'):
            continue
        codigo = None if papel == 'admin' else codigo
        if papel != 'admin' and codigo is None:
            continue
        try:
            codigo = int(codigo) if codigo is not None else None
        except (TypeError, ValueError):
            continue
        if papel == papel_ator and codigo == codigo_ator:
            continue
        if (papel, codigo) in vistos:
            continue
        vistos.add((papel, codigo))
        linhas.append({
            'destinatario_papel': papel,
            'destinatario_codigo': codigo,
            'tipo': tipo, 'titulo': titulo, 'mensagem': mensagem,
            'ator_papel': papel_ator, 'ator_codigo': codigo_ator,
            'ator_nome': nome_ator,
            'entidade': entidade, 'entidade_codigo': entidade_codigo,
        })
    if not linhas:
        return 0
    try:
        return escritas_orm.gravar_notificacoes(
            linhas,
            lambda linhas_supabase: (
                supabase.table('notificacoes').insert(linhas_supabase)
                .execute(), len(linhas_supabase))[1])
    except Exception:
        logger.exception('Falha ao gravar notificacao %s (tabela existe?)', tipo)
        return 0


def _query(supabase, papel, codigo, operacao='select'):
    if papel is None or (papel != 'admin' and codigo is None):
        return None
    tabela = supabase.table('notificacoes')
    if operacao == 'update':
        query = tabela.update(
            {'lida': True, 'lida_em': datetime.now(FUSO_SP).isoformat()})
    else:
        query = tabela.select('*')
    query = query.eq('destinatario_papel', papel)
    if papel == 'admin':
        query = query.is_('destinatario_codigo', 'null')
    else:
        query = query.eq('destinatario_codigo', codigo)
    return query


def formatar(linha):
    criado = linha.get('criado_em')
    quando = ''
    try:
        momento = parser.parse(str(criado)) if criado else None
        if momento:
            if momento.tzinfo is None:
                momento = momento.replace(tzinfo=ZoneInfo('UTC'))
            quando = momento.astimezone(FUSO_SP).strftime('%d/%m/%Y às %H:%M')
    except Exception:
        quando = str(criado or '')
    return {
        'id': linha.get('id'), 'tipo': linha.get('tipo') or '',
        'titulo': linha.get('titulo') or 'Atualização',
        'mensagem': linha.get('mensagem') or '',
        'ator_nome': linha.get('ator_nome') or 'Sistema',
        'ator_papel': linha.get('ator_papel') or '',
        'quando': quando, 'lida': bool(linha.get('lida')),
    }


def listar(supabase, papel, codigo, desde):
    """Polling do sino: lista, nao lidas e novidades desde um id."""
    def _notificacoes_supabase():
        resp = _query(supabase, papel, codigo) \
            .order('id', desc=True).limit(30).execute()
        linhas = resp.data or []
        nao_lidas = sum(1 for l in linhas if not l.get('lida'))
        # Contagem real pode passar de 30; busca so as nao lidas.
        try:
            resp_nl = _query(supabase, papel, codigo) \
                .eq('lida', False).limit(200).execute()
            nao_lidas = len(resp_nl.data or [])
        except Exception:
            pass
        return linhas, nao_lidas

    try:
        linhas, nao_lidas = leituras_orm.notificacoes_do_destinatario(
            papel, codigo, _notificacoes_supabase)
        itens = [formatar(l) for l in linhas]
        # desde=0 tambem conta: sem isso, quem abriu a tela sem
        # nenhuma notificacao nunca recebia a primeira (ultimoId=0).
        novos = [i for i in itens if (i['id'] or 0) > desde]
        return {
            'disponivel': True, 'nao_lidas': nao_lidas,
            'itens': itens, 'novos': novos,
            'ultimo_id': itens[0]['id'] if itens else desde,
        }
    except Exception:
        logger.exception('Notificacoes indisponiveis (tabela existe?)')
        return {'disponivel': False, 'nao_lidas': 0,
                'itens': [], 'novos': [], 'ultimo_id': desde}


def marcar_lidas(supabase, papel, codigo, dados):
    """Marca como lidas (todas ou ids), so as do proprio destinatario."""
    try:
        ids = [int(i) for i in (dados.get('ids') or [])
               if str(i).isdigit()]

        def _marcar_lidas_supabase():
            query = _query(supabase, papel, codigo, 'update')
            if ids:
                query = query.in_('id', ids)
            query.eq('lida', False).execute()

        escritas_orm.marcar_notificacoes_lidas(
            papel, codigo, ids, _marcar_lidas_supabase)
        return {'ok': True}
    except Exception:
        logger.exception('Falha ao marcar notificacoes como lidas')
        return {'ok': False, 'disponivel': False}
