"""Servico de notificacoes: gravar, listar e marcar lidas.

Sem request: contexto traz ator e flag; destinatario e
explicito (papel/codigo da sessao, lidos pela view).
Pagamento notifica so admin: quem decide destinatario e o
servico do dominio, nunca este modulo.
"""

import logging
import re
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

from dateutil import parser

from . import escritas_orm, leituras_orm, push, tenant
from .servicos import ContextoOperacao
from .validade import parse_data, status_validade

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
    'aluno_inativado': ('Cadastro de aluno',
        'Confira o aluno na sua lista; o acesso dele está pausado.'),
    'aluno_reativado': ('Cadastro de aluno',
        'Confira o aluno na sua lista; o acesso dele voltou.'),
    'instrutor_novo': ('Cadastro de instrutor',
        'Complete seu cadastro no primeiro acesso.'),
    'instrutor_editado': ('Cadastro de instrutor',
        'Confira seus dados atualizados.'),
    'instrutor_excluido': ('Cadastro de instrutor',
        'Fale com a administração se isso não era esperado.'),
    'instrutor_inativado': ('Cadastro de instrutor',
        'Confira a equipe; o acesso do instrutor está pausado.'),
    'instrutor_reativado': ('Cadastro de instrutor',
        'Confira a equipe; o acesso do instrutor voltou.'),
    'plano_editado': ('Planos', 'Confira o valor atual do seu plano.'),
    'aula_experimental': ('Agenda',
        'Confira a aula experimental na sua agenda.'),
    'aula_presenca': ('Agenda',
        'Confira a aula na agenda; o visitante compareceu.'),
    'aula_falta': ('Agenda',
        'Confira a aula na agenda; o visitante faltou.'),
    'aula_cancelada': ('Agenda',
        'Confira a agenda; a aula foi cancelada.'),
    'aula_convertida': ('Agenda',
        'Confira o novo aluno na sua lista.'),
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
    'lgpd_exclusao_concluida': ('Privacidade',
        'Nenhuma ação necessária.'),
    'treino_vencendo': ('Treinos',
        'Fale com seu instrutor sobre a renovação do treino.'),
    'treino_vencido': ('Treinos',
        'Fale com seu instrutor para renovar seu treino.'),
    'avaliacao_vencendo': ('Avaliação física',
        'Agende sua próxima avaliação com seu instrutor.'),
    'avaliacao_vencida': ('Avaliação física',
        'Agende uma nova avaliação com seu instrutor.'),
}

# Acao esperada muda conforme quem recebe: quem e o assunto nao
# recebe ordem de conferir o proprio cadastro em terceira pessoa.
ACOES_POR_PAPEL = {
    ('cadastro_validado', 'aluno'): 'Nenhuma ação necessária.',
    ('cadastro_validado', 'instrutor'):
        'Nenhuma ação necessária na conferência.',
    ('cadastro_sinalizado', 'aluno'):
        'Corrija pelo Meu cadastro.',
    ('cadastro_sinalizado', 'admin'):
        'Resolva ou devolva na fila de conferência.',
    ('cadastro_devolvido', 'aluno'):
        'Corrija pelo Meu cadastro.',
    ('cadastro_devolvido', 'instrutor'):
        'Acompanhe a correção do seu aluno.',
    ('aluno_editado', 'aluno'): 'Confira seus dados no seu perfil.',
    ('aluno_editado', 'instrutor'):
        'Confira os dados atualizados do seu aluno.',
    ('aluno_inativado', 'instrutor'):
        'Acompanhe a regularização do seu aluno.',
    ('aluno_reativado', 'instrutor'):
        'Seu aluno voltou a ter acesso.',
    ('aluno_inativado', 'admin'):
        'Acompanhe a regularização do aluno.',
    ('instrutor_inativado', 'admin'):
        'Confira a equipe e os alunos vinculados.',
    ('instrutor_reativado', 'admin'):
        'Confira a equipe; o acesso voltou.',
    ('treino_vencendo', 'instrutor'):
        'Renove ou monte o próximo treino do seu aluno.',
    ('treino_vencido', 'instrutor'):
        'Renove o treino do seu aluno.',
    ('avaliacao_vencendo', 'instrutor'):
        'Agende a próxima avaliação do seu aluno.',
    ('avaliacao_vencida', 'instrutor'):
        'Agende uma nova avaliação para o seu aluno.',
    ('avaliacao_nova', 'admin'):
        'Acompanhe pelo KPI de avaliações da academia.',
}


def _destino(tipo, entidade, entidade_codigo, papel, codigo):
    """Tela do assunto, so quando ha assunto para abrir.

    Sem destino, tocar no card apenas marca como lida (pedido do
    Jonathan): nada de cair numa home generica fingindo assunto.
    """
    if tipo.startswith('pagamento'):
        return '/dashboard/?abrir=faturamento' if papel == 'admin' else ''
    if tipo.startswith('lgpd'):
        return '/meus-dados/'
    if tipo == 'cadastro_completado':
        return '/conferencia/' if papel == 'instrutor' else '/importacao/#fila'
    if tipo in ('cadastro_ok_instrutor', 'cadastro_sinalizado') \
            and papel == 'admin':
        return '/importacao/#fila'
    if tipo in ('cadastro_sinalizado', 'cadastro_devolvido',
                'cadastro_pendente') and papel == 'aluno' and codigo:
        return f'/perfil/{codigo}/?cadastro=aberto'
    if tipo == 'cadastro_pendente' and papel == 'instrutor' and codigo:
        return f'/dashboard_instrutor/{codigo}/?cadastro=aberto'
    if tipo in ('cadastro_resolvido', 'cadastro_devolvido') \
            and papel == 'instrutor':
        return '/conferencia/'
    if tipo in ('treino_novo', 'exercicios_novos', 'exercicio_editado',
                'avaliacao_nova', 'plano_editado', 'aluno_editado',
                'treino_vencendo', 'treino_vencido',
                'avaliacao_vencendo', 'avaliacao_vencida') \
            and papel == 'aluno' and codigo:
        return f'/perfil/{codigo}/'
    if tipo in ('treino_vencendo', 'treino_vencido',
                'avaliacao_vencendo', 'avaliacao_vencida',
                'aula_experimental', 'aula_presenca',
                'aula_falta', 'aula_cancelada',
                'aula_convertida') \
            and papel == 'instrutor' and codigo:
        return f'/dashboard_instrutor/{codigo}/'
    if tipo in ('aula_presenca', 'aula_falta',
                'aula_cancelada', 'aula_convertida',
                'avaliacao_nova') \
            and papel == 'admin':
        return '/dashboard/'
    if tipo in ('instrutor_novo', 'instrutor_editado') \
            and papel == 'instrutor' and codigo:
        return f'/dashboard_instrutor/{codigo}/?cadastro=aberto'
    if tipo in ('aluno_inativado', 'aluno_reativado',
                'instrutor_inativado', 'instrutor_reativado',
                'aluno_excluido', 'instrutor_excluido') \
            and papel in ('admin', 'instrutor'):
        return ('/dashboard/' if papel == 'admin'
                else f'/dashboard_instrutor/{codigo}/'
                if codigo else '')
    return ''


def _segunda_pessoa(tipo, papel, codigo, entidade, entidade_codigo,
                    titulo, mensagem):
    """Texto para quem e o assunto: 'seu cadastro', nao o nome dele.

    Corrige tambem notificacao antiga ja gravada em terceira
    pessoa; para admin/instrutor falando de outra pessoa, o nome
    continua, porque ali ele identifica de quem se trata.
    """
    proprio = (entidade == papel and codigo is not None
               and str(entidade_codigo) == str(codigo))
    detalhe = mensagem.split(':', 1)[1].strip() \
        if ':' in mensagem else ''
    if tipo == 'cadastro_validado' and proprio:
        return ('Seu cadastro foi validado',
                'O seu cadastro foi validado e fechado pela '
                'administração. Está tudo certo por aqui.')
    if tipo == 'cadastro_sinalizado' and papel == 'aluno':
        texto = ('Seu instrutor sinalizou uma divergência no seu '
                 'cadastro')
        if detalhe:
            texto += f': {detalhe}'
        return 'Divergência no seu cadastro', texto
    if tipo == 'cadastro_devolvido' and proprio:
        return ('Seu cadastro foi devolvido para correção',
                'A administração devolveu o seu cadastro para '
                'correção. Corrija pelo Meu cadastro.')
    if tipo == 'aluno_editado' and papel == 'aluno':
        texto = 'Os seus dados foram atualizados'
        if detalhe:
            texto += f': {detalhe}'
        return 'Seus dados foram atualizados', texto
    if tipo == 'aluno_excluido' and papel == 'aluno':
        return ('Seu cadastro foi encerrado',
                'A administração excluiu ou inativou o seu '
                'cadastro. Fale com a academia se isso não era '
                'esperado.')
    if tipo == 'avaliacao_nova' and papel == 'aluno' \
            and 'Você recebeu' not in mensagem:
        return ('Você recebeu uma nova avaliação física',
                'Você recebeu uma nova avaliação física do seu '
                'instrutor. Confira sua evolução no seu perfil.')
    if tipo == 'lgpd_exclusao_recusada':
        return ('Sua solicitação foi recusada', mensagem)
    return titulo, mensagem


def gravar(contexto, supabase, destinatarios, tipo, titulo,
           mensagem, entidade=None, entidade_codigo=None, ator=None):
    """Grava notificacao para cada (papel, codigo) distinto.

    Admin e destinatario unico (codigo None): todos os admins veem.
    Nunca notifica o proprio ator no mesmo papel/codigo, para nao
    gerar reload na tela de quem acabou de agir. Falha (tabela
    ausente) e registrada e ignorada: a escrita principal ja ocorreu.
    """
    if not contexto.modulo_ativo('notificacoes'):
        logger.warning(
            'Push/notificacao barrados: modulo notificacoes '
            'desligado para a academia (tipo %s)', tipo)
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
            'tipo': tipo,
            'titulo': titulo.get(papel, titulo.get('admin', ''))
            if isinstance(titulo, dict) else titulo,
            'mensagem': mensagem.get(papel, mensagem.get('admin', ''))
            if isinstance(mensagem, dict) else mensagem,
            'ator_papel': papel_ator, 'ator_codigo': codigo_ator,
            'ator_nome': nome_ator,
            'entidade': entidade, 'entidade_codigo': entidade_codigo,
        })
    if not linhas:
        logger.info(
            'Push/notificacao sem destinatario valido (tipo %s)',
            tipo)
        return 0
    # Uma linha por destinatario: falha em um destinatario nao
    # pode derrubar os outros no mesmo lote. Era a assimetria
    # vista na inativacao (e-mail saiu, instrutor nao foi avisado).
    gravadas = 0
    for linha in linhas:
        try:
            gravadas += escritas_orm.gravar_notificacoes(
                [linha],
                lambda linhas_supabase: (
                    supabase.table('notificacoes').insert(linhas_supabase)
                    .execute(), len(linhas_supabase))[1]) or 0
        except Exception:
            logger.exception(
                'Falha ao gravar notificacao %s para %s/%s',
                tipo, linha.get('destinatario_papel'),
                linha.get('destinatario_codigo'))
    if gravadas:
        try:
            push.enviar_linhas(
                getattr(contexto.academia, "pk", None), linhas)
        except Exception:
            logger.exception("Falha no push das notificacoes")
    return gravadas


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
    # H02: fallback com chave secreta carrega academia_id no
    # predicado; admin da academia A nao marca lidas da B.
    query = tenant.filtrar_query_supabase(
        query, coluna_existe=leituras_orm.coluna_tenant_existe())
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
    acao = ACOES_POR_PAPEL.get((tipo, papel_destino), acao)
    mensagem_limpa = re.sub(
        r'\s*\[\d{4}-\d{2}-\d{2}\]\s*$', '',
        linha.get('mensagem') or '')
    titulo, mensagem = _segunda_pessoa(
        tipo, papel_destino, codigo_destino, linha.get('entidade'),
        linha.get('entidade_codigo'),
        linha.get('titulo') or 'Atualização',
        mensagem_limpa)
    destino = _destino(
        tipo, linha.get('entidade'), linha.get('entidade_codigo'),
        papel_destino, codigo_destino)
    ator_papel = linha.get('ator_papel') or 'sistema'
    return {
        'id': linha.get('id'), 'tipo': tipo,
        'titulo': titulo, 'mensagem': mensagem,
        'ator_nome': linha.get('ator_nome') or 'Sistema',
        'ator_papel': ator_papel,
        'ator_papel_rotulo': PAPEIS_ROTULOS.get(
            ator_papel, ator_papel),
        'origem': origem, 'acao': acao,
        'destino': destino, 'tem_destino': bool(destino),
        'quando': quando, 'lida': bool(linha.get('lida')),
        'estado': 'Lida' if linha.get('lida') else 'Nova',
    }



# Avisos de vencimento: varredura no polling, com trava de tempo
# por destinatario e dedupe por (tipo, entidade, validade). Sem
# cron novo e sem spam: cada validade avisa uma vez vencendo e
# uma vez vencida; renovar a data gera aviso novo na proxima janela.
_avisos_cache = {}
AVISOS_INTERVALO_SEGUNDOS = 1800


def _avisos_existentes(supabase, papel, codigo):
    try:
        query = _query(supabase, papel, codigo)
        resp = query.in_('tipo', [
            'treino_vencendo', 'treino_vencido',
            'avaliacao_vencendo', 'avaliacao_vencida',
        ]).limit(200).execute()
        return {(l.get('tipo'), l.get('entidade_codigo'),
                 (l.get('mensagem') or ''))
                for l in (resp.data or [])}
    except Exception:
        return set()


def gerar_avisos_validade(supabase, papel, codigo, hoje=None):
    """Avisa aluno/instrutor de treino/avaliacao vencendo/vencido.

    So o ultimo treino/avaliacao de cada aluno conta (historico
    antigo vencido nao vira spam). Admin acompanha pelo KPI.
    """
    if papel not in ('aluno', 'instrutor') or codigo is None:
        return 0
    chave = (tenant.academia_id(), papel, codigo)
    agora = time.monotonic()
    if agora - _avisos_cache.get(
            chave, -AVISOS_INTERVALO_SEGUNDOS) < AVISOS_INTERVALO_SEGUNDOS:
        return 0
    _avisos_cache[chave] = agora
    hoje = hoje or date.today()
    try:
        filtros = ({'cod_aluno': codigo} if papel == 'aluno'
                   else {'cod_instrutor': codigo})
        treinos = leituras_orm.treinos_validade(
            lambda: supabase.table('treino').select('*')
            .eq('cod_aluno' if papel == 'aluno' else 'cod_instrutor',
                codigo).execute().data or [], **filtros)
        avaliacoes = leituras_orm.avaliacoes_validade(
            lambda: supabase.table('avaliacao_fisica').select('*')
            .eq('cod_aluno' if papel == 'aluno' else 'cod_instrutor',
                codigo).execute().data or [], **filtros)
    except Exception:
        logger.exception('Avisos de validade indisponiveis')
        return 0
    from .validade import _ultimos_por_aluno
    existentes = _avisos_existentes(supabase, papel, codigo)
    contexto = ContextoOperacao(ator=('sistema', None, 'Sistema'))
    gerados = 0
    itens = [
        ('treino', _ultimos_por_aluno(treinos, 'data_inicio',
                                      'data_final'),
         'data_final', 'cod_treino'),
        ('avaliacao', _ultimos_por_aluno(avaliacoes, 'data_avaliacao',
                                         'validade_ate'),
         'validade_ate', 'id'),
    ]
    for especie, linhas, campo, pk in itens:
        for linha in linhas:
            status = status_validade(linha.get(campo), hoje)
            if status['estado'] not in ('vencendo', 'vencido'):
                continue
            validade = status['validade']
            tipo = f"{especie}_{status['estado']}"
            marca = validade.isoformat()
            if any(t == tipo and str(c) == str(linha.get(pk))
                   and marca in m for t, c, m in existentes):
                continue
            data_br = validade.strftime('%d/%m/%Y')
            dias = status['dias']
            if papel == 'aluno':
                if especie == 'treino':
                    titulo = ('Seu treino está vencendo'
                              if dias >= 0 else 'Seu treino venceu')
                    mensagem = (
                        f"Seu treino expira em {dias} dia(s) "
                        f"({data_br})." if dias > 0 else
                        f"Seu treino expira hoje ({data_br})."
                        if dias == 0 else
                        f"Seu treino venceu em {data_br}.")
                else:
                    titulo = ('Sua avaliação está vencendo'
                              if dias >= 0 else 'Sua avaliação venceu')
                    mensagem = (
                        f"Sua avaliação física vale até {data_br} "
                        f"({dias} dia(s))." if dias >= 0 else
                        f"Sua avaliação física venceu em {data_br}.")
                mensagem += f" [{marca}]"
            else:
                nome = 'seu aluno'
                try:
                    aluno = leituras_orm.aluno_por_id(
                        linha.get('cod_aluno'),
                        lambda: (supabase.table('aluno').select('*')
                                 .eq('cod_aluno',
                                     linha.get('cod_aluno'))
                                 .execute().data or [{}])[0])
                    nome = aluno.get('nome_completo') or nome
                except Exception:
                    pass
                rotulo = 'treino' if especie == 'treino' else 'avaliação'
                titulo = (f"{rotulo.capitalize()} de {nome} "
                          f"{'vencendo' if dias >= 0 else 'vencido'}")
                mensagem = (
                    f"O {rotulo} de {nome} "
                    f"{'expira em ' + str(dias) + ' dia(s)' if dias > 0 else 'expira hoje' if dias == 0 else 'venceu'} "
                    f"({data_br}). [{marca}]")
            gerados += gravar(
                contexto, supabase, [(papel, codigo)], tipo, titulo,
                mensagem, especie, linha.get(pk))
    return gerados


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
        gerar_avisos_validade(supabase, papel, codigo)
    except Exception:
        logger.exception('Avisos de validade falharam no polling')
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
