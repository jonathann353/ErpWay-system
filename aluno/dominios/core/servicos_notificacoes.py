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

from . import escritas_orm, leituras_orm, tenant
from .servicos import ContextoOperacao

logger = logging.getLogger(__name__)
FUSO_SP = ZoneInfo('America/Sao_Paulo')

PAPEIS_ROTULOS = {
    'admin': 'Administração', 'instrutor': 'Instrutor',
    'aluno': 'Aluno', 'sistema': 'Sistema',
    'dono_plataforma': 'Dono da plataforma',
}

# Origem (onde aconteceu) e acao esperada de quem recebe, por
# tipo. Texto da notificacao nasce claro no emissor; aqui fica
# o rotulo estavel para o card nao depender de mensagem generica.
ORIGENS = {
    'cadastro_completado': ('Completar cadastro',
        'Confira o cadastro e registre seu OK ou sinalize a divergência.'),
    'cadastro_ok_instrutor': ('Conferência de cadastro',
        'Valide o cadastro para fechar a conferência.'),
    'cadastro_sinalizado': ('Conferência de cadastro',
        'Confira a divergência e resolva, devolva ou corrija o cadastro.'),
    'cadastro_validado': ('Conferência de cadastro',
        'Nenhuma ação necessária: o cadastro foi fechado.'),
    'cadastro_resolvido': ('Conferência de cadastro',
        'Confira de novo e registre seu OK ou sinalize outra divergência.'),
    'cadastro_devolvido': ('Conferência de cadastro',
        'Corrija o cadastro pelo Meu cadastro para a fila andar.'),
    'cadastro_pendente': ('Completar cadastro',
        'Abra Meu cadastro e complete os dados que faltam.'),
    'aluno_novo': ('Cadastro de aluno', 'Confira o aluno na sua lista.'),
    'aluno_editado': ('Cadastro de aluno', 'Confira os dados atualizados.'),
    'aluno_excluido': ('Cadastro de aluno', 'Confira sua lista de alunos.'),
    'instrutor_novo': ('Cadastro de instrutor',
        'Complete seu cadastro no primeiro acesso.'),
    'instrutor_editado': ('Cadastro de instrutor',
        'Confira seus dados atualizados.'),
    'instrutor_excluido': ('Cadastro de instrutor',
        'Fale com a administração se isso não era esperado.'),
    'plano_editado': ('Planos', 'Confira o valor atual do seu plano.'),
    'aula_experimental': ('Agenda',
        'Confira a aula experimental na sua agenda.'),
    'treino_novo': ('Treinos', 'Abra seu perfil para ver o treino.'),
    'treino_concluido': ('Treinos', 'Confira a evolução do aluno.'),
    'exercicio_concluido': ('Treinos', 'Confira a evolução do aluno.'),
    'exercicio_editado': ('Treinos', 'Confira o exercício atualizado.'),
    'exercicios_novos': ('Treinos', 'Confira os exercícios do seu treino.'),
    'avaliacao_nova': ('Avaliação física',
        'Confira sua evolução no perfil.'),
    'pagamento_pix': ('Pagamentos Pix',
        'Acompanhe o Pix no Faturamento.'),
    'pagamento_pix_cancelado': ('Pagamentos Pix',
        'Confira o Faturamento; o aluno pode gerar outro Pix.'),
    'pagamento_aprovado': ('Pagamentos Pix',
        'Confira o pagamento no Faturamento.'),
    'pagamento_status': ('Pagamentos Pix',
        'Confira o status no Faturamento.'),
    'convite_aceito': ('Primeiro acesso',
        'Confira o cadastro e acompanhe o completar cadastro.'),
    'lgpd_exclusao_solicitada': ('Privacidade',
        'Decida a solicitação em Privacidade / Meus dados.'),
    'lgpd_exclusao_recusada': ('Privacidade',
        'Confira o motivo em Meus dados.'),
}


def _destino(tipo, entidade, entidade_codigo, papel, codigo):
    """Tela onde quem recebe resolve/ve o assunto (sem impersonar)."""
    if tipo.startswith('pagamento'):
        return '/dashboard/?abrir=faturamento'
    if tipo.startswith('lgpd'):
        return '/meus-dados/'
    if tipo == 'cadastro_completado':
        return '/conferencia/' if papel == 'instrutor' else '/importacao/#fila'
    if tipo in ('cadastro_ok_instrutor', 'cadastro_sinalizado') \
            and papel == 'admin':
        return '/importacao/#fila'
    if tipo == 'cadastro_sinalizado' and papel == 'aluno' and codigo:
        return f'/perfil/{codigo}/?cadastro=aberto'
    if tipo == 'cadastro_resolvido':
        return '/conferencia/'
    if tipo == 'cadastro_devolvido' and papel == 'aluno' and codigo:
        return f'/perfil/{codigo}/?cadastro=aberto'
    if tipo == 'cadastro_pendente' and papel == 'aluno' and codigo:
        return f'/perfil/{codigo}/?cadastro=aberto'
    if papel == 'admin':
        if tipo in ('aluno_novo', 'convite_aceito'):
            return '/dashboard/'
        return '/dashboard/'
    if papel == 'instrutor' and codigo:
        if tipo in ('cadastro_validado', 'instrutor_editado',
                    'instrutor_novo'):
            return f'/dashboard_instrutor/{codigo}/?cadastro=aberto' \
                if tipo == 'instrutor_novo' else \
                f'/dashboard_instrutor/{codigo}/'
        return f'/dashboard_instrutor/{codigo}/'
    if papel == 'aluno' and codigo:
        return f'/perfil/{codigo}/'
    return ''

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


def gravar_direto(academia, ator, destinatarios, tipo, titulo,
                  mensagem, entidade=None, entidade_codigo=None):
    """Notifica fora de request de academia (aceite de convite).

    Tenant nasce da academia do convite, nunca do cliente; o
    carimbo de academia_id segue o escopo como nas outras vias.
    """
    from django.conf import settings
    from supabase import create_client

    contexto = ContextoOperacao(academia=academia, ator=ator)
    supabase = create_client(
        settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)
    academia_id = getattr(academia, 'pk', None)
    if academia_id is None:
        return gravar(contexto, supabase, destinatarios, tipo,
                      titulo, mensagem, entidade=entidade,
                      entidade_codigo=entidade_codigo)
    with tenant.escopo(academia_id):
        return gravar(contexto, supabase, destinatarios, tipo,
                      titulo, mensagem, entidade=entidade,
                      entidade_codigo=entidade_codigo)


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


def formatar(linha, papel=None, codigo=None):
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
    tipo = linha.get('tipo') or ''
    origem, acao = ORIGENS.get(
        tipo, ('Sistema', 'Confira a atualização na tela indicada.'))
    papel_destino = papel or linha.get('destinatario_papel')
    codigo_destino = codigo if codigo is not None else \
        linha.get('destinatario_codigo')
    ator_papel = linha.get('ator_papel') or 'sistema'
    return {
        'id': linha.get('id'), 'tipo': tipo,
        'titulo': linha.get('titulo') or 'Atualização',
        'mensagem': linha.get('mensagem') or '',
        'ator_nome': linha.get('ator_nome') or 'Sistema',
        'ator_papel': ator_papel,
        'ator_papel_rotulo': PAPEIS_ROTULOS.get(
            ator_papel, ator_papel),
        'origem': origem, 'acao': acao,
        'destino': _destino(
            tipo, linha.get('entidade'),
            linha.get('entidade_codigo'),
            papel_destino, codigo_destino),
        'quando': quando, 'lida': bool(linha.get('lida')),
        'estado': 'Lida' if linha.get('lida') else 'Nova',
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
        itens = [formatar(l, papel, codigo) for l in linhas]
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
            resposta = query.eq('lida', False).execute()
            return len(resposta.data or [])

        marcadas = escritas_orm.marcar_notificacoes_lidas(
            papel, codigo, ids, _marcar_lidas_supabase)
        return {'ok': True, 'marcadas': marcadas or 0}
    except Exception:
        logger.exception('Falha ao marcar notificacoes como lidas')
        return {'ok': False, 'disponivel': False}
