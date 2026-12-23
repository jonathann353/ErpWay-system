import uuid
import random
import logging
import mercadopago
import hashlib
import hmac
import json
import csv
import base64
import io
import re
import time
import unicodedata
import contextvars
import matplotlib
matplotlib.use('Agg')  # sem GUI: o servidor roda fora da thread principal
import matplotlib.pyplot as plt
from django.http import HttpResponse
from django.template.loader import render_to_string
# from weasyprint import HTML
from dateutil import parser
from django.conf import settings
from datetime import datetime, timedelta, date
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest, JsonResponse
from django.http import HttpResponseForbidden
import requests
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from supabase import create_client, Client
from .decorators import login_required_custom
from .mercadopago_diag import cpf_valido, resumir_erro_mp, tipo_credencial
from . import autenticacao, convites, escritas_orm, leituras_orm, tenant
from . import pix as pix_mod
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.cache import never_cache
from datetime import datetime
from zoneinfo import ZoneInfo
from django.contrib.auth.hashers import make_password, check_password
from django.contrib.auth import get_user_model
from django.core.validators import validate_email
from django.db import DatabaseError, IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.core.cache import cache
from xml.sax.saxutils import escape as xml_escape


sdk = mercadopago.SDK(settings.MERCADO_PAGO_ACCESS_TOKEN)
supabase: Client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)
api = requests.Session()
api.headers.update({"X-API-Key": settings.API_FLASK_KEY})

# Timeout de leitura generoso para o cold start do Render, mas com
# teto: pagina nao pode ficar pendurada esperando a API acordar.
API_TIMEOUT = (3.05, 12)
# Cold start: a primeira tentativa acorda a API no Render e pode
# estourar o timeout; a segunda, depois de uma espera curta, pega a
# API ja acordada. Teto total aproximado: 12 + 2 + 18 = 32s, e as
# buscas da tela rodam em paralelo, entao nao soma por chamada.
API_TIMEOUT_RETRY = (3.05, 18)
API_RETRY_ESPERA_SEGUNDOS = 2

def _api_get(url):
    """GET idempotente na API Flask, com uma nova tentativa.

    So leitura repete: timeout/erro de conexao na primeira tentativa
    espera um pouco e tenta de novo com timeout maior, para absorver
    o cold start sem exigir recarregar a pagina. Escrita nunca passa
    por aqui. Se a segunda tentativa tambem falhar, a excecao sobe
    para o chamador degradar a tela como ja fazia.
    """
    try:
        return requests.get(url, headers={"X-API-Key": settings.API_FLASK_KEY},
                            timeout=API_TIMEOUT)
    except (requests.exceptions.Timeout,
            requests.exceptions.ConnectionError) as erro:
        logger.warning('API Flask nao respondeu na primeira tentativa '
                       '(%s); tentando de novo apos o cold start',
                       type(erro).__name__)
        time.sleep(API_RETRY_ESPERA_SEGUNDOS)
        return requests.get(url, headers={"X-API-Key": settings.API_FLASK_KEY},
                            timeout=API_TIMEOUT_RETRY)

def _api_dados(url, chave='dados', vazio_404=False):
    """Fallback de leitura na API Flask, ja no formato das telas.

    So roda sem ORM configurado ou se a leitura ORM falhar. Erro
    HTTP vira excecao para a degradacao que cada view ja tinha;
    404 de colecao vazia devolve lista vazia quando pedido.
    """
    response = _api_get(url)
    if vazio_404 and response.status_code == 404:
        return []
    response.raise_for_status()
    dados = response.json()
    if chave is None:
        return dados
    return dados.get(chave, []) if isinstance(dados, dict) else []


def _api_aluno(cod_aluno):
    linhas = _api_dados(
        f'https://api-flask-academia.onrender.com/busca/aluno/{cod_aluno}')
    return linhas[0] if linhas else {}


def _api_treinos_aluno(cod_aluno):
    dados = _api_dados(
        f'https://api-flask-academia.onrender.com/detalhes/treino/aluno/{cod_aluno}',
        chave=None, vazio_404=True)
    return dados if isinstance(dados, list) else []


def _log_erro_api(mensagem, erro):
    """Falha esperada da API vira uma linha; erro inesperado mantem traceback."""
    if isinstance(erro, requests.exceptions.RequestException):
        logger.warning('%s (%s)', mensagem, type(erro).__name__)
    else:
        logger.exception(mensagem)

def _paralelo(**tarefas):
    """Executa buscas independentes ao mesmo tempo.

    Antes cada tela somava os tempos: API alunos + API instrutores +
    Supabase pagamentos + ... em fila. Em paralelo o tempo da pagina
    vira o da chamada mais lenta, nao a soma de todas. Excecao de uma
    tarefa nao derruba as outras: volta como valor para o chamador
    tratar com a degradacao que ja existia.
    """
    if not tarefas:
        return {}
    def rodar(fn):
        try:
            return fn()
        except Exception as e:
            return e
    # Tenant da requisicao precisa atravessar para as threads,
    # senao a busca paralela leria sem escopo (B01).
    contexto = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=min(8, len(tarefas))) as ex:
        futuros = {nome: ex.submit(contexto.run, rodar, fn)
                   for nome, fn in tarefas.items()}
        return {nome: f.result() for nome, f in futuros.items()}

logger = logging.getLogger(__name__)

FUSO_SP = ZoneInfo('America/Sao_Paulo')

# Mensagem unica: nao revelar se o usuario existe, se a senha errou
# ou se a conta esta desativada.
LOGIN_ERRO_GENERICO = 'Usuário ou senha inválidos.'
LOGIN_BLOQUEIO = 'Muitas tentativas. Aguarde alguns minutos e tente de novo.'


def _login_chave_tentativas(request, username):
    ip = request.META.get('REMOTE_ADDR') or 'sem-ip'
    bruto = f"{str(username or '').strip().lower()}|{ip}"
    return 'login-tentativas:' + hashlib.sha256(bruto.encode()).hexdigest()


def _login_bloqueado(request, username):
    tentativas = cache.get(_login_chave_tentativas(request, username), 0)
    return tentativas >= max(1, settings.LOGIN_MAX_TENTATIVAS)


def _login_registrar_falha(request, username):
    chave = _login_chave_tentativas(request, username)
    janela = max(60, settings.LOGIN_JANELA_SEGUNDOS)
    try:
        cache.incr(chave)
    except ValueError:
        cache.set(chave, 1, timeout=janela)


def _login_limpar_falhas(request, username):
    cache.delete(_login_chave_tentativas(request, username))


def _conta_ativa(user):
    """So um falso explicito desativa; null legado nao tranca a conta."""
    valor = user.get('is_active')
    if valor is None:
        return True
    if isinstance(valor, str):
        return valor.strip().lower() not in ('false', 'f', '0', 'nao', 'não')
    return bool(valor)


def _todos_pagamentos_dashboard(tamanho_pagina=1000):
    """Todos os pagamentos para os KPIs, sem teto silencioso.

    Com ORM configurado le direto do PostgreSQL; sem ORM, pagina o
    PostgREST como antes. A tabela de recentes continua mostrando
    so os 50 primeiros na view.
    """
    return leituras_orm.pagamentos_dashboard(
        lambda: _todos_pagamentos_dashboard_supabase(tamanho_pagina))


def _todos_pagamentos_dashboard_supabase(tamanho_pagina=1000):
    linhas = []
    inicio = 0
    while True:
        resp = supabase.table('pagamentos') \
            .select('aluno, valor, status, criado_em, academia_id') \
            .order('criado_em', desc=True) \
            .range(inicio, inicio + tamanho_pagina - 1).execute()
        pagina = resp.data or []
        linhas.extend(pagina)
        if len(pagina) < tamanho_pagina:
            return linhas
        inicio += tamanho_pagina

def _hoje_sp():
    """Hoje no fuso do usuario; o servidor roda em UTC e a noite em
    Sao Paulo o date.today() ja virou o dia, deslocando o grafico."""
    return datetime.now(FUSO_SP).date()

def _parse_data(valor):
    """Data de uma coluna date/datetime, sem deslocar o dia pelo fuso."""
    if isinstance(valor, datetime):
        momento = valor if valor.tzinfo else valor.replace(tzinfo=FUSO_SP)
        return momento.astimezone(FUSO_SP).date()
    if isinstance(valor, date):
        return valor
    texto = str(valor or '').strip()
    if not texto:
        return None
    # Coluna date do PostgREST vem como YYYY-MM-DD. Nao passar por
    # parser com fuso aqui: a data gravada e o dia que deve contar.
    if len(texto) == 10:
        for formato in ('%Y-%m-%d', '%d/%m/%Y'):
            try:
                return datetime.strptime(texto, formato).date()
            except ValueError:
                pass
    try:
        momento = parser.parse(texto)
    except (ValueError, TypeError):
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=FUSO_SP)
    return momento.astimezone(FUSO_SP).date()


def _dia_criacao_treino(treino):
    """Dia do treino no grafico, no fuso de Sao Paulo.

    Prefere criado_em/created_at quando a tabela tem; sem carimbo de
    criacao, usa data_inicio. No schema atual de public.treino nao ha
    criado_em, portanto data_inicio e a unica data disponivel e um
    treino criado hoje com inicio em outro dia nao aparece em hoje.
    """
    for campo in ('criado_em', 'created_at'):
        dia = _parse_data(treino.get(campo))
        if dia:
            return dia
    return _parse_data(treino.get('data_inicio'))


def _treinos_semana(cod_instrutor, hoje):
    """Treinos do instrutor por dia nos ultimos 7 dias.

    Retorna tambem a fonte usada, para a tela rotular o grafico com
    honestidade: 'criado_em' quando a coluna existe, 'data_inicio'
    enquanto o schema nao tem carimbo de criacao. Nao filtra por
    data_final nem conclusao: todo treino do instrutor conta.
    """
    inicio = hoje - timedelta(days=6)
    try:
        cod_instrutor = int(cod_instrutor)
    except (TypeError, ValueError):
        pass
    def _treinos_semana_fallback():
        # criado_em pode nao existir em banco antigo; nesse caso o
        # select falha e caimos para data_inicio, sem quebrar.
        for colunas in ('cod_treino, data_inicio, criado_em, academia_id',
                        'cod_treino, data_inicio, criado_em',
                        'cod_treino, data_inicio'):
            try:
                resp = supabase.table('treino').select(colunas) \
                    .eq('cod_instrutor', cod_instrutor).execute()
                if getattr(resp, 'error', None):
                    raise RuntimeError(str(resp.error))
                return resp.data or []
            except Exception:
                continue
        return []

    try:
        linhas = leituras_orm.treinos_do_instrutor(
            cod_instrutor, _treinos_semana_fallback)
    except Exception:
        linhas = []
    fonte = ('criado_em' if any(t.get('criado_em') for t in linhas)
             else 'data_inicio')
    por_dia = {}
    for treino in linhas or []:
        dia = _dia_criacao_treino(treino)
        if dia and inicio <= dia <= hoje:
            por_dia[dia] = por_dia.get(dia, 0) + 1
    labels, valores = [], []
    for i in range(6, -1, -1):
        dia_ref = hoje - timedelta(days=i)
        labels.append(dia_ref.strftime('%d/%m'))
        valores.append(por_dia.get(dia_ref, 0))
    return labels, valores, fonte


def limpar_none(valor):
    # A API/banco pode devolver o texto 'None'; nunca exibir isso como nome.
    if valor is None:
        return ''
    texto = str(valor).strip()
    return '' if texto.lower() in ('none', 'null', 'undefined') else texto


def _preparar_aulas_experimentais(aulas, mapa_instrutores=None, planos=None):
    """Enriquece aulas experimentais para card e modal de detalhes.

    So usa campos que existem em public.aulas_experimentais (nome, email,
    telefone, tipo, cod_plano_interesse, cod_instrutor, data_aula,
    hora_aula, objetivo, observacoes, status, criado_em). Campo vazio
    continua vazio: a tela mostra "Nao informado", sem inventar dado.
    Retorna (aulas, detalhes) na mesma ordem; o indice liga a linha
    clicada ao detalhe no modal.
    """
    mapa_instrutores = mapa_instrutores or {}
    mapa_planos = {}
    for plano in planos or []:
        if isinstance(plano, dict) and plano.get('id') is not None:
            mapa_planos[plano['id']] = limpar_none(plano.get('nome'))
            mapa_planos[str(plano['id'])] = limpar_none(plano.get('nome'))
    detalhes = []
    for aula in aulas or []:
        if not isinstance(aula, dict):
            continue
        cod_instrutor = aula.get('cod_instrutor')
        nome_instrutor = (limpar_none(aula.get('nome_instrutor'))
                          or mapa_instrutores.get(cod_instrutor)
                          or mapa_instrutores.get(str(cod_instrutor))
                          or 'Não atribuído')
        aula['nome_instrutor'] = nome_instrutor
        data_aula = _parse_data(aula.get('data_aula'))
        data_br = data_aula.strftime('%d/%m/%Y') if data_aula else limpar_none(aula.get('data_aula'))
        hora_curta = limpar_none(aula.get('hora_aula'))[:5]
        aula['data_br'] = data_br
        aula['hora_curta'] = hora_curta
        criado = None
        if aula.get('criado_em'):
            try:
                criado = parser.parse(str(aula['criado_em']))
                if criado.tzinfo is None:
                    criado = criado.replace(tzinfo=FUSO_SP)
                criado = criado.astimezone(FUSO_SP).strftime('%d/%m/%Y às %H:%M')
            except (ValueError, TypeError):
                criado = limpar_none(aula.get('criado_em'))
        tipo = limpar_none(aula.get('tipo')).lower()
        detalhes.append({
            'nome': limpar_none(aula.get('nome')),
            'email': limpar_none(aula.get('email')),
            'telefone': limpar_none(aula.get('telefone')),
            'tipo_label': {'visitante': 'Visitante', 'aluno': 'Aluno novo'}.get(tipo, limpar_none(aula.get('tipo'))),
            'data_br': data_br,
            'hora_curta': hora_curta,
            'objetivo': limpar_none(aula.get('objetivo')),
            'observacoes': limpar_none(aula.get('observacoes')),
            'status': limpar_none(aula.get('status')),
            'nome_instrutor': nome_instrutor,
            'plano_nome': mapa_planos.get(aula.get('cod_plano_interesse'))
                          or mapa_planos.get(str(aula.get('cod_plano_interesse'))) or '',
            'criado_em_br': criado or '',
        })
    return aulas or [], detalhes

def nome_completo(nome, sobrenome=None):
    return ' '.join(x for x in (limpar_none(nome), limpar_none(sobrenome)) if x)

def status_bool(valor):
    """Status canonico: boolean na tabela aluno/instrutor.

    Aceita os formatos que ja circularam entre banco, API Flask e
    formularios: boolean, 1/0 e textos como 'Ativo', 'true', 'False'.
    Retorna None para valor desconhecido, sem inventar status.
    """
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)) and valor in (0, 1):
        return bool(valor)
    if isinstance(valor, str):
        texto = valor.strip().lower()
        if texto in ('ativo', 'ativa', 'true', 't', 'sim', 's', 'on', '1'):
            return True
        if texto in ('inativo', 'inativa', 'false', 'f', 'nao', 'não', 'n', 'off', '0'):
            return False
    return None

def status_texto(valor):
    """Rotulo de exibicao do status real; desconhecido fica neutro."""
    resultado = status_bool(valor)
    if resultado is True:
        return 'Ativo'
    if resultado is False:
        return 'Inativo'
    texto = limpar_none(valor)
    return texto if texto else 'Sem status'


def _linhas_supabase(tabela, coluna, ids):
    """Mapa {codigo: linha} pelo ORM, com fallback Supabase.

    Nome historico mantido para os chamadores. Usado quando uma tela
    precisa completar campos; com ORM as linhas ja vem completas da
    tabela, sem depender da API Flask acordar.
    """
    ids = [i for i in dict.fromkeys(ids or []) if i is not None]
    if not ids:
        return {}
    try:
        return leituras_orm.linhas_compartilhadas_por_ids(
            tabela, coluna, ids,
            lambda: {linha.get(coluna): linha for linha in (
                supabase.table(tabela).select('*')
                .in_(coluna, ids).execute().data or [])})
    except Exception:
        logger.exception('Falha ao completar campos de %s', tabela)
        return {}

def _completar(registro, linha, campos):
    """Preenche campo ausente/vazio com o valor real da tabela."""
    if not linha:
        return registro
    for campo in campos:
        if registro.get(campo) in (None, '') and linha.get(campo) not in (None, ''):
            registro[campo] = linha.get(campo)
    return registro

def _foto_url(registro):
    foto = limpar_none(registro.get('foto_url') or registro.get('foto') or registro.get('url_foto'))
    return foto if foto.startswith(('http://', 'https://', '/')) else ''

def _erro_api(response, padrao):
    """Mensagem amigavel da API, sem HTML cru nem detalhe interno."""
    try:
        dados = response.json()
        if isinstance(dados, dict):
            msg = limpar_none(dados.get('erro') or dados.get('message') or dados.get('mensagem'))
            if msg and '<' not in msg and len(msg) <= 200:
                return msg
    except Exception:
        pass
    return padrao

CATALOGO_GIF_BASE = 'https://raw.githubusercontent.com/jonathann353/way-exercicios-catalogo/main/'
_catalogo_gif_cache = {'quando': 0, 'itens': [], 'tentativa': 0}
_gif_memo = {}

def _norm_exercicio(texto):
    texto = unicodedata.normalize('NFD', str(texto or '').lower())
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', ' ', texto)).strip()

def _tokens_exercicio(texto):
    stop = {'de','da','do','das','dos','com','sem','na','no','nas','nos','em','e','a','o','barra','halteres','haltere','polia','cabo','maquina','banco','smith','guiado'}
    tokens = []
    for palavra in _norm_exercicio(texto).split():
        if len(palavra) > 3 and palavra.endswith('s'):
            palavra = palavra[:-1]
        if len(palavra) > 1 and palavra not in stop:
            tokens.append(palavra)
    return tokens

def _catalogo_gifs():
    agora = time.time()
    if _catalogo_gif_cache['itens'] and agora - _catalogo_gif_cache['quando'] < 600:
        return _catalogo_gif_cache['itens']
    # Cache negativo: se a busca falhou ha pouco, nao repetir a cada
    # exercicio da pagina (era um timeout por exercicio).
    if agora - _catalogo_gif_cache['tentativa'] < 60:
        return _catalogo_gif_cache['itens']
    _catalogo_gif_cache['tentativa'] = agora
    try:
        resp = requests.get(CATALOGO_GIF_BASE + 'catalogo.json', timeout=(3.05, 5))
        resp.raise_for_status()
        dados = resp.json()
        itens = dados if isinstance(dados, list) else dados.get('exercicios', [])
        itens = [i for i in itens if isinstance(i, dict) and i.get('nome') and i.get('gif')]
        if itens:
            _catalogo_gif_cache.update(quando=agora, itens=itens)
        return itens
    except Exception:
        logger.exception('Falha ao buscar catalogo de GIFs')
        return _catalogo_gif_cache['itens']

def gif_do_exercicio(nome):
    """Resolve GIF/instrucao do catalogo Way no servidor, pelo nome."""
    chave = _norm_exercicio(nome)
    if chave in _gif_memo:
        return _gif_memo[chave]
    resultado = _gif_do_exercicio_sem_memo(nome)
    if len(_gif_memo) < 500:
        _gif_memo[chave] = resultado
    return resultado

def _gif_do_exercicio_sem_memo(nome):
    alvo = _tokens_exercicio(nome)
    if not alvo:
        return '', ''
    discriminantes = {'reto','inclinado','declinado','sentado','deitado','frontal','lateral','curvada','curvado','alternada','alternado','unilateral','bilateral','livre','guiado'}
    ranking = []
    for item in _catalogo_gifs():
        tokens = _tokens_exercicio(item.get('nome', '') + ' ' + str(item.get('slug', '')).replace('-', ' '))
        if not tokens:
            continue
        if any(d in alvo and d not in tokens for d in discriminantes):
            continue
        inter = len([w for w in alvo if w in tokens])
        if not inter:
            continue
        score = (inter / min(len(alvo), len(tokens))) * 0.7 + (inter / (len(alvo) + len(tokens) - inter)) * 0.3
        if _norm_exercicio(nome) == _norm_exercicio(item.get('nome')):
            score = 1
        ranking.append((score, item))
    ranking.sort(key=lambda x: x[0], reverse=True)
    if ranking and ranking[0][0] >= 0.55 and (len(ranking) == 1 or ranking[0][0] - ranking[1][0] >= 0.08):
        item = ranking[0][1]
        return CATALOGO_GIF_BASE + item['gif'].lstrip('/'), item.get('instrucoes') or ''
    return '', ''

def so_admin(request):
    return request.session.get('papel') == 'admin'

def so_instrutor(request):
    return request.session.get('papel') == 'instrutor'

def _academia_sessao(request):
    """Academia vinculada da sessao, ou None (legado sem tenant)."""
    academia = getattr(request, 'academia_obj', None)
    if academia is not None:
        return academia
    academia_id = request.session.get('academia_id')
    if not academia_id:
        return None
    from django.db import DatabaseError

    from .models_plataforma import Academia

    try:
        academia = (Academia.objects.using(convites.alias())
                    .filter(pk=academia_id).first())
    except DatabaseError:
        return None
    request.academia_obj = academia
    return academia

def _modulo_ativo(request, nome):
    """B04: flag da academia governa; legado sem tenant segue ligado."""
    academia = _academia_sessao(request)
    if academia is None:
        return True
    try:
        return academia.modulo_ativo(nome)
    except Exception:
        logger.exception('Falha ao ler modulo %s da academia', nome)
        return True

def _alunos_ativos_agora():
    alunos = leituras_orm.alunos(
        lambda: _api_dados(
            'https://api-flask-academia.onrender.com/listar/aluno'))
    return sum(1 for aluno in alunos
               if status_bool(aluno.get('status')) is True)

def _limite_alunos_atingido(request):
    """(atingido, limite, plano) p/ cadastro/ativacao de aluno.

    Sem academia/plano conhecido nao trava (legado). Contagem e a
    mesma fonte das telas, ja filtrada pelo tenant (B01).
    """
    academia = _academia_sessao(request)
    if academia is None or academia.limite_alunos_ativos is None:
        return False, None, ''
    try:
        ativos = _alunos_ativos_agora()
    except Exception:
        logger.exception('Falha ao contar alunos ativos p/ limite')
        return False, academia.limite_alunos_ativos, academia.plano_saas
    return (ativos >= academia.limite_alunos_ativos,
            academia.limite_alunos_ativos, academia.plano_saas)

def _mensagem_limite(limite, plano):
    return (
        f'Limite do plano {plano} atingido: {limite} alunos ativos. '
        'Para cadastrar ou ativar outro aluno, faca upgrade do '
        'plano ou inative um aluno. Nenhum aluno existente foi '
        'alterado.')

def aluno_do_instrutor(request, cod_aluno):
    if not so_instrutor(request):
        return False
    linha = _linha('aluno', 'cod_aluno', cod_aluno)
    dono = linha.get('Cod_instrutor')
    sessao = request.session.get('cod_instrutor')
    try:
        return dono is not None and int(dono) == int(sessao)
    except (TypeError, ValueError):
        return dono == sessao

def pode_ver_aluno(request, cod_aluno):
    papel = request.session.get('papel')
    if papel == 'aluno':
        return request.session.get('cod_aluno') == cod_aluno
    return aluno_do_instrutor(request, cod_aluno)

def pode_agir_como_aluno(request, cod_aluno):
    return request.session.get('papel') == 'aluno' and request.session.get('cod_aluno') == cod_aluno

def pode_ver_instrutor(request, cod_instrutor):
    return so_instrutor(request) and request.session.get('cod_instrutor') == cod_instrutor

def treino_do_instrutor(request, cod_treino):
    if not so_instrutor(request):
        return False
    linha = _linha('treino', 'cod_treino', cod_treino)
    dono = linha.get('cod_instrutor')
    sessao = request.session.get('cod_instrutor')
    try:
        return dono is not None and int(dono) == int(sessao)
    except (TypeError, ValueError):
        return dono == sessao

# --- Notificacoes e reflexo imediato entre paginas -------------------
# Arquitetura: polling curto (8s) de /notificacoes/ por papel/vinculo.
# SSE exigiria infra de longa duracao; polling funciona no Django
# local e no Render sem servico novo. Cada escrita relevante grava
# linhas em public.notificacoes para os destinatarios certos; a tela
# aberta detecta id novo, avisa no sino/toast e recarrega os dados
# (sem atropelar modal aberto: nesse caso mostra botao Atualizar).
# Sem a tabela, tudo degrada: escrita principal nunca quebra e o
# sino avisa que falta rodar o SQL (docs/sql/notificacoes.sql).

def _ator(request):
    papel = request.session.get('papel') or 'sistema'
    codigo = (request.session.get('cod_aluno') if papel == 'aluno'
              else request.session.get('cod_instrutor') if papel == 'instrutor' else None)
    nome = limpar_none(request.session.get('username')) or {
        'admin': 'Administrador', 'instrutor': 'Instrutor',
        'aluno': 'Aluno'}.get(papel, 'Sistema')
    return papel, codigo, nome

def _linha(tabela, coluna, codigo):
    """Uma linha pelo ORM (compartilhada/planos), fallback Supabase."""
    if codigo is None:
        return {}
    try:
        return leituras_orm.linha_compartilhada(
            tabela, coluna, codigo,
            lambda: (supabase.table(tabela).select('*')
                     .eq(coluna, codigo).limit(1)
                     .execute().data or [{}])[0] or {})
    except Exception:
        return {}

def _nome_pessoa(tabela, coluna, codigo, padrao=''):
    linha = _linha(tabela, coluna, codigo)
    return nome_completo(linha.get('nome'), linha.get('sobrenome')) or padrao

def _notificar(request, destinatarios, tipo, titulo, mensagem,
               entidade=None, entidade_codigo=None, ator=None):
    """Grava notificacao para cada (papel, codigo) distinto.

    Admin e destinatario unico (codigo None): todos os admins veem.
    Nunca notifica o proprio ator no mesmo papel/codigo, para nao
    gerar reload na tela de quem acabou de agir. Falha (tabela
    ausente) e registrada e ignorada: a escrita principal ja ocorreu.
    """
    if not _modulo_ativo(request, 'notificacoes'):
        return 0
    papel_ator, codigo_ator, nome_ator = ator or _ator(request)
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

def _destinatario_atual(request):
    papel = request.session.get('papel')
    if papel == 'admin':
        return papel, None
    if papel == 'instrutor':
        return papel, request.session.get('cod_instrutor')
    if papel == 'aluno':
        return papel, request.session.get('cod_aluno')
    return None, None

def _query_notificacoes(request, operacao='select'):
    papel, codigo = _destinatario_atual(request)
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

def _formatar_notificacao(linha):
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

def notificacoes(request):
    """Polling do sino: lista, nao lidas e novidades desde um id."""
    if _destinatario_atual(request)[0] is None:
        return JsonResponse({'erro': 'Não autorizado.'}, status=403)
    try:
        desde = int(request.GET.get('desde') or 0)
    except ValueError:
        desde = 0
    def _notificacoes_supabase():
        resp = _query_notificacoes(request) \
            .order('id', desc=True).limit(30).execute()
        linhas = resp.data or []
        nao_lidas = sum(1 for l in linhas if not l.get('lida'))
        # Contagem real pode passar de 30; busca so as nao lidas.
        try:
            resp_nl = _query_notificacoes(request) \
                .eq('lida', False).limit(200).execute()
            nao_lidas = len(resp_nl.data or [])
        except Exception:
            pass
        return linhas, nao_lidas

    try:
        papel, codigo = _destinatario_atual(request)
        linhas, nao_lidas = leituras_orm.notificacoes_do_destinatario(
            papel, codigo, _notificacoes_supabase)
        itens = [_formatar_notificacao(l) for l in linhas]
        # desde=0 tambem conta: sem isso, quem abriu a tela sem
        # nenhuma notificacao nunca recebia a primeira (ultimoId=0).
        novos = [i for i in itens if (i['id'] or 0) > desde]
        return JsonResponse({
            'disponivel': True, 'nao_lidas': nao_lidas,
            'itens': itens, 'novos': novos,
            'ultimo_id': itens[0]['id'] if itens else desde,
        })
    except Exception:
        logger.exception('Notificacoes indisponiveis (tabela existe?)')
        return JsonResponse({'disponivel': False, 'nao_lidas': 0,
                             'itens': [], 'novos': [], 'ultimo_id': desde})

def notificacoes_lidas(request):
    """Marca como lidas (todas ou ids), so as do proprio destinatario."""
    if request.method != 'POST':
        return JsonResponse({'erro': 'Método não permitido.'}, status=405)
    if _destinatario_atual(request)[0] is None:
        return JsonResponse({'erro': 'Não autorizado.'}, status=403)
    try:
        dados = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        dados = {}
    try:
        ids = [int(i) for i in (dados.get('ids') or [])
               if str(i).isdigit()]

        def _marcar_lidas_supabase():
            query = _query_notificacoes(request, 'update')
            if ids:
                query = query.in_('id', ids)
            query.eq('lida', False).execute()

        papel, codigo = _destinatario_atual(request)
        escritas_orm.marcar_notificacoes_lidas(
            papel, codigo, ids, _marcar_lidas_supabase)
        return JsonResponse({'ok': True})
    except Exception:
        logger.exception('Falha ao marcar notificacoes como lidas')
        return JsonResponse({'ok': False, 'disponivel': False}, status=200)

def assinatura_webhook_valida(request, payment_id):
    segredo = settings.MERCADO_PAGO_WEBHOOK_SECRET
    if not segredo:
        return False

    x_signature = request.headers.get('x-signature', '')
    x_request_id = request.headers.get('x-request-id', '')

    partes = dict(
        item.split('=', 1) for item in x_signature.split(',') if '=' in item
    )
    ts = partes.get('ts')
    v1 = partes.get('v1')
    if not ts or not v1:
        return False

    manifest = f"id:{payment_id};request-id:{x_request_id};ts:{ts};"
    esperado = hmac.new(
        segredo.encode(), manifest.encode(), hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(esperado, v1)

@login_required_custom
def Aluno(request):
    # Página legada duplicada; a gestão de alunos vive na dashboard do admin.
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return redirect('dashboard')

def editar_aluno(request, cod_aluno):
    """Admin edita qualquer aluno; instrutor, só aluno vinculado a ele.

    Ambos a partir da própria área (modal), sem impersonação.
    """
    eh_admin = so_admin(request)
    eh_proprio_aluno = pode_agir_como_aluno(request, cod_aluno)
    if not eh_admin and not eh_proprio_aluno and not aluno_do_instrutor(request, cod_aluno):
        return render(request, '403.html', status=403)
    if eh_admin:
        destino, destino_kwargs = 'dashboard', {}
    elif eh_proprio_aluno:
        destino, destino_kwargs = 'perfil', {'cod_aluno': cod_aluno}
    else:
        destino = 'dashboard_instrutor'
        destino_kwargs = {'cod_instrutor': request.session.get('cod_instrutor')}
    if request.method != "POST":
        return redirect(destino, **destino_kwargs)

    def inteiro(valor):
        try:
            return int(valor) if valor not in (None, '') else None
        except (TypeError, ValueError):
            return None

    nome_digitado = (request.POST.get("nome") or '').strip()
    sobrenome = (request.POST.get("sobrenome") or '').strip()
    if "sobrenome" not in request.POST and ' ' in nome_digitado:
        nome_digitado, sobrenome = nome_digitado.split(' ', 1)
    # Nunca apagar dado: campo ausente/vazio no formulario preserva o
    # valor atual (o modal pode nao ter recebido o campo da API).
    dados = {"nome": nome_digitado}
    for campo_post, campo_banco in (("sobrenome", "sobrenome"), ("cpf", "documento"),
                                    ("email", "email"), ("telefone", "telefone")):
        valor = (request.POST.get(campo_post) or '').strip()
        if valor:
            dados[campo_banco] = valor
    if sobrenome and "sobrenome" not in dados:
        dados["sobrenome"] = sobrenome
    status_novo = status_bool(request.POST.get("status"))
    if status_novo is not None:
        dados["status"] = status_novo
    if inteiro(request.POST.get("Cod_instrutor")) is not None:
        dados["Cod_instrutor"] = inteiro(request.POST.get("Cod_instrutor"))
    if inteiro(request.POST.get("plano")) is not None:
        dados["Cod_plano"] = inteiro(request.POST.get("plano"))
    if not dados["nome"]:
        messages.error(request, 'Informe o nome do aluno.')
        return redirect(destino, **destino_kwargs)
    if not eh_admin:
        # Instrutor/aluno não transferem aluno nem trocam plano pelo modal.
        dados.pop("Cod_instrutor", None)
        dados.pop("Cod_plano", None)
    if eh_proprio_aluno:
        # Aluno edita só os dados de contato dele.
        for campo in ("documento", "status"):
            dados.pop(campo, None)
    antes = _linha('aluno', 'cod_aluno', cod_aluno)
    if not antes:
        return render(request, '403.html', status=403)
    if eh_admin:
        # Relacao cruzada recusada antes de qualquer escrita.
        if dados.get('Cod_instrutor') is not None and not _linha(
                'instrutor', 'cod_instrutor',
                dados['Cod_instrutor']):
            return render(request, '403.html', status=403)
        if dados.get('Cod_plano') is not None and not _linha(
                'planos', 'id', dados['Cod_plano']):
            return render(request, '403.html', status=403)
    if eh_admin and dados.get('status') is True \
            and status_bool(antes.get('status')) is not True:
        atingido, limite, plano = _limite_alunos_atingido(request)
        if atingido:
            messages.error(request, _mensagem_limite(limite, plano))
            return redirect(destino, **destino_kwargs)
    try:
        escritas_orm.atualizar_aluno(
            cod_aluno, dados,
            lambda dados_supabase: supabase.table("aluno")
            .update(dados_supabase).eq("cod_aluno", cod_aluno).execute())
    except Exception as e:
        logger.exception('Erro ao atualizar aluno %s', cod_aluno)
        messages.error(request, 'Nao foi possivel atualizar o aluno agora. Tente de novo em alguns minutos.')
        return redirect(destino, **destino_kwargs)
    _revogar_convite_se_mudou(request, 'aluno', cod_aluno, antes, dados)
    messages.success(request, 'Aluno atualizado com sucesso!')
    # Notificacao e efeito colateral: falha aqui nao pode virar
    # "Erro ao atualizar aluno" depois de o aluno ja ter sido salvo.
    try:
        mudancas = []
        if antes.get('Cod_instrutor') != dados.get('Cod_instrutor', antes.get('Cod_instrutor')):
            mudancas.append('instrutor alterado para ' + (
                _nome_pessoa('instrutor', 'cod_instrutor', dados.get('Cod_instrutor'), 'novo instrutor')))
        if antes.get('Cod_plano') != dados.get('Cod_plano', antes.get('Cod_plano')):
            plano = _linha('planos', 'id', dados.get('Cod_plano'))
            mudancas.append('plano alterado para ' + (limpar_none(plano.get('nome')) or 'novo plano'))
        if 'status' in dados and status_bool(antes.get('status')) != dados['status']:
            mudancas.append('status agora é ' + ('Ativo' if dados['status'] else 'Inativo'))
        if not mudancas:
            mudancas.append('dados do cadastro atualizados')
        nome_aluno = nome_completo(dados.get('nome'), dados.get('sobrenome') or antes.get('sobrenome'))
        destinatarios = [('aluno', cod_aluno), ('admin', None),
                         ('instrutor', antes.get('Cod_instrutor')),
                         ('instrutor', dados.get('Cod_instrutor', antes.get('Cod_instrutor')))]
        _notificar(request, destinatarios, 'aluno_editado',
                   'Cadastro do aluno atualizado',
                   f"{nome_aluno}: " + '; '.join(mudancas) + '.',
                   'aluno', cod_aluno)
    except Exception:
        logger.exception('Aluno %s atualizado, mas falhou ao notificar', cod_aluno)
    return redirect(destino, **destino_kwargs)


def editar_instrutor(request, cod_instrutor):
    """Admin edita o instrutor a partir da área dele (modal)."""
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    nome = (request.POST.get("nome") or '').strip()
    if not nome:
        messages.error(request, 'Informe o nome do instrutor.')
        return redirect('dashboard')
    # Nunca apagar dado: campo vazio/ausente preserva o valor atual.
    dados = {"nome": nome}
    for campo in ("num_confef", "telefone", "email", "funcao"):
        valor = (request.POST.get(campo) or '').strip()
        if valor:
            dados[campo] = valor
    status_novo = status_bool(request.POST.get("status"))
    if status_novo is not None:
        dados["status"] = status_novo
    antes = _linha('instrutor', 'cod_instrutor', cod_instrutor)
    if not antes:
        return render(request, '403.html', status=403)
    try:
        escritas_orm.atualizar_instrutor(
            cod_instrutor, dados,
            lambda dados_supabase: supabase.table("instrutor")
            .update(dados_supabase).eq("cod_instrutor", cod_instrutor)
            .execute())
        _revogar_convite_se_mudou(
            request, 'instrutor', cod_instrutor, antes, dados)
        messages.success(request, 'Instrutor atualizado com sucesso!')
        _notificar(request, [('instrutor', cod_instrutor)], 'instrutor_editado',
                   'Seu cadastro foi atualizado',
                   'A administração atualizou seus dados de instrutor.',
                   'instrutor', cod_instrutor)
    except Exception as e:
        logger.exception('Erro ao atualizar instrutor %s', cod_instrutor)
        messages.error(request, 'Nao foi possivel atualizar o instrutor agora. Tente de novo em alguns minutos.')
    return redirect('dashboard')


def _excluir_com_fallback(tabela, coluna, codigo, rotulo):
    """Exclui de verdade; se vínculo (FK) impedir, inativa e avisa.

    Retorna (ok, mensagem). Nunca quebra vínculo nem apaga histórico
    financeiro/avaliativo ligado ao registro. Pelo ORM quando
    configurado; o fallback reproduz o caminho Supabase anterior,
    com o status inativo no formato da coluna de cada tabela
    (aluno: texto 'false'; instrutor: booleano).
    """
    status_inativo = 'false' if tabela == 'aluno' else False

    def fallback_supabase():
        try:
            supabase.table(tabela).delete().eq(coluna, codigo).execute()
            return 'excluido'
        except Exception:
            supabase.table(tabela).update(
                {"status": status_inativo}).eq(coluna, codigo).execute()
            return 'inativado'

    try:
        modo = escritas_orm.excluir_ou_inativar(
            tabela, codigo, fallback_supabase)
    except Exception:
        logger.exception('Erro ao excluir/inativar %s %s', tabela, codigo)
        return False, f'Nao foi possivel excluir {rotulo.lower()} agora. Tente de novo em alguns minutos.'
    if modo == 'inativado':
        return True, (f'{rotulo} tem registros vinculados (treinos, pagamentos ou '
                      'avaliações), então não foi apagado: foi inativado.')
    return True, f'{rotulo} excluído com sucesso!'


def excluir_aluno(request, cod_aluno):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    antes = _linha('aluno', 'cod_aluno', cod_aluno)
    if not antes:
        return render(request, '403.html', status=403)
    ok, msg = _excluir_com_fallback("aluno", "cod_aluno", cod_aluno, 'Aluno')
    if ok:
        _revogar_convite_primeiro_acesso(request, 'aluno', cod_aluno)
    (messages.success if ok else messages.error)(request, msg)
    if ok:
        nome_aluno = nome_completo(antes.get('nome'), antes.get('sobrenome')) or 'Aluno'
        _notificar(request, [('instrutor', antes.get('Cod_instrutor')),
                             ('aluno', cod_aluno)], 'aluno_excluido',
                   'Aluno removido da sua lista',
                   f"{nome_aluno} foi excluído ou inativado pela administração.",
                   'aluno', cod_aluno)
    return redirect('dashboard')


def excluir_instrutor(request, cod_instrutor):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    if not _linha('instrutor', 'cod_instrutor', cod_instrutor):
        return render(request, '403.html', status=403)
    ok, msg = _excluir_com_fallback("instrutor", "cod_instrutor", cod_instrutor, 'Instrutor')
    if ok:
        _revogar_convite_primeiro_acesso(
            request, 'instrutor', cod_instrutor)
    (messages.success if ok else messages.error)(request, msg)
    if ok:
        _notificar(request, [('instrutor', cod_instrutor)], 'instrutor_excluido',
                   'Cadastro de instrutor encerrado',
                   'A administração excluiu ou inativou seu cadastro de instrutor.',
                   'instrutor', cod_instrutor)
    return redirect('dashboard')


def formatar_brl(valor):
    """Valor monetario pt-BR sem o simbolo: 350 -> '350,00'."""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return ''
    texto = f"{numero:,.2f}"  # 1,234.56
    return texto.replace(',', 'X').replace('.', ',').replace('X', '.')


def plano_atual_do_aluno(cod_aluno):
    """Plano vigente lido do banco (Cod_plano + planos via ORM).

    A mensalidade exibida nao pode vir do ultimo pagamento: se o admin
    troca o plano, o banco muda na hora e a tela do aluno tem que
    mostrar o plano/valor novos, igual ao Pix, que ja le do banco.
    """
    try:
        linha = leituras_orm.aluno_por_id(
            cod_aluno,
            lambda: (supabase.table('aluno').select('Cod_plano, academia_id')
                     .eq('cod_aluno', cod_aluno)
                     .execute().data or [{}])[0] or {})
        cod_plano = linha.get('Cod_plano')
        if not cod_plano:
            return {}
        plano = leituras_orm.plano_por_id(
            cod_plano,
            lambda: (supabase.table('planos').select('*')
                     .eq('id', cod_plano).execute().data or [{}])[0] or {})
        if not plano:
            return {'Cod_plano': cod_plano}
        return {'Cod_plano': cod_plano, 'plano_nome': limpar_none(plano.get('nome')),
                'valor_mensalidade': plano.get('valor_mensal'),
                'valor_mensalidade_fmt': formatar_brl(plano.get('valor_mensal'))}
    except Exception:
        logger.exception('Falha ao buscar plano atual do aluno %s', cod_aluno)
        return {}


@never_cache
def perfil(request, cod_aluno):
    aluno = {}
    treinos = []
    avaliacoes = []
    ultima_avaliacao = None
    mapa_instrutores = {}
    dia = datetime.now()
    data_formatada = dia.strftime('%d/%m/%Y')
    ano = datetime.now().year

    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    # Buscas independentes em paralelo pelo ORM; a API Flask so
    # entra como fallback sem ORM ou em erro de leitura.
    _buscas = _paralelo(
        aluno=lambda: leituras_orm.aluno_por_id(
            cod_aluno, lambda: _api_aluno(cod_aluno)),
        instrutores=lambda: leituras_orm.instrutores(
            lambda: _api_dados(
                'https://api-flask-academia.onrender.com/listar/instrutor')),
        treinos=lambda: leituras_orm.treinos_do_aluno_com_exercicios(
            cod_aluno, lambda: _api_treinos_aluno(cod_aluno)),
        avaliacoes=lambda: leituras_orm.avaliacoes_do_aluno(
            cod_aluno,
            lambda: _api_dados(
                f'https://api-flask-academia.onrender.com/avaliacoes/do/aluno/{cod_aluno}',
                chave='avaliacoes', vazio_404=True)),
        pagamentos=lambda: leituras_orm.pagamentos_do_aluno(
            cod_aluno,
            lambda: supabase.table('pagamentos').select("*")
            .eq("aluno", cod_aluno).order("criado_em", desc=True)
            .execute().data or []),
        plano=lambda: plano_atual_do_aluno(cod_aluno),
        catalogo=_catalogo_gifs,
    )

    try:
        if isinstance(_buscas['aluno'], Exception):
            raise _buscas['aluno']
        aluno = _buscas['aluno'] or {}
    except Exception as e:
        _log_erro_api(f'Erro ao buscar aluno {cod_aluno}', e)
        messages.error(request, 'Nao foi possivel carregar os dados do aluno agora.')

    try:
        if isinstance(_buscas['instrutores'], Exception):
            raise _buscas['instrutores']
        mapa_instrutores = {
            int(instrutor.get('cod_instrutor')): instrutor.get('nome')
            for instrutor in (_buscas['instrutores'] or [])
            if isinstance(instrutor, dict)
            and instrutor.get('cod_instrutor') is not None
        }
    except Exception as e:
        _log_erro_api('Erro ao buscar instrutores', e)
        messages.error(request, 'Nao foi possivel carregar os instrutores agora.')

    cod_instrutor = None  # Define fora do if para evitar UnboundLocalError

    if aluno:
        # Completa campos que /busca/aluno nao devolve e mapeia nomes
        # que a tela le (cpf, foto_url, data_cadastro, documento Pix).
        linha_aluno = _linhas_supabase('aluno', 'cod_aluno', [cod_aluno]).get(cod_aluno, {})
        _completar(aluno, linha_aluno, ('documento', 'foto', 'foto_url', 'data_cadastro',
                                        'criado_em', 'created_at', 'Cod_plano', 'status'))
        # Cod_plano da tabela manda: a API pode devolver valor antigo.
        if linha_aluno.get('Cod_plano') not in (None, ''):
            aluno['Cod_plano'] = linha_aluno.get('Cod_plano')
        aluno['status'] = status_texto(aluno.get('status'))
        aluno['documento'] = limpar_none(aluno.get('documento') or aluno.get('cpf'))
        aluno['cpf'] = aluno['documento']
        digitos_doc = re.sub(r'\D', '', aluno['documento'])
        aluno['identificationType'] = 'CNPJ' if len(digitos_doc) == 14 else 'CPF'
        aluno['foto_url'] = _foto_url(aluno)
        cadastro = aluno.get('data_cadastro') or aluno.get('criado_em') or aluno.get('created_at')
        try:
            aluno['data_cadastro'] = parser.parse(str(cadastro)).strftime('%d/%m/%Y') if cadastro else ''
        except Exception:
            aluno['data_cadastro'] = limpar_none(cadastro)

        # Captura e força o tipo inteiro
        cod_instrutor_raw = aluno.get('Cod_instrutor') or aluno.get('cod_instrutor')
        try:
            cod_instrutor = int(cod_instrutor_raw) if cod_instrutor_raw else None
        except (ValueError, TypeError):
            cod_instrutor = None

        # Usa mapa_instrutores com int nas chaves
        aluno['nome_instrutor'] = mapa_instrutores.get(cod_instrutor, 'Não atribuído')

    # 🔍 Buscar treinos e exercícios
        try:
            if isinstance(_buscas['treinos'], Exception):
                raise _buscas['treinos']
            dados_treinos = _buscas['treinos'] or []
            if True:
                if isinstance(dados_treinos, list):
                    for item in dados_treinos:
                        treino_data = item.get('treino', {})

                        # Conversão segura das datas
                        data_inicio = treino_data.get('data_inicio')
                        data_final = treino_data.get('data_final')

                        try:
                            data_inicio = datetime.strptime(data_inicio, '%Y-%m-%d').date() if data_inicio else None
                        except Exception:
                            data_inicio = None

                        try:
                            data_final = datetime.strptime(data_final, '%Y-%m-%d').date() if data_final else None
                        except Exception:
                            data_final = None

                        treino = {
                            'cod_treino': treino_data.get('cod_treino'),
                            'tipo_treino': treino_data.get('tipo_treino'),
                            'objetivo': treino_data.get('objetivo'),
                            'observacoes': treino_data.get('observacoes'),
                            'data_inicio': data_inicio,
                            'data_final': data_final,
                            'conclusao': status_bool(treino_data.get('conclusao', treino_data.get('treino_concluido'))) is True,
                            'exercicios': []
                        }

                        exercicios = treino_data.get('exercicios', [])
                        for ex in exercicios:
                            # API Flask/tabela exercicio usam 'exercicio' e
                            # 'repeticao'; aceita tambem os nomes antigos.
                            nome_ex = (ex.get('exercicio') or ex.get('nome_exercicio')
                                       or ex.get('nome') or '')
                            if str(nome_ex).strip().lower() in ('none', 'null'):
                                nome_ex = ''
                            gif_url = ex.get('gif_url') or ex.get('gif') or ex.get('url_gif') or ex.get('imagem') or ''
                            gif_instrucao = ''
                            if not gif_url and nome_ex:
                                gif_url, gif_instrucao = gif_do_exercicio(nome_ex)
                            treino['exercicios'].append({
                                'cod_exercicio': ex.get('cod_exercicio'),
                                'nome_exercicio': nome_ex,
                                'serie': ex.get('serie'),
                                'repeticoes': ex.get('repeticao', ex.get('repeticoes')),
                                'carga': ex.get('carga'),
                                'intervalo': ex.get('intervalo'),
                                'observacao': limpar_none(ex.get('observacao') or ex.get('observacoes')),
                                'concluido': status_bool(ex.get('concluido')) is True,
                                'gif_url': gif_url,
                                'gif_instrucao': gif_instrucao
                            })

                        # conclusao real vem dos exercicios: true so com
                        # todos feitos; NULL/divergente sincroniza na tabela.
                        if treino['exercicios']:
                            conclusao_real = all(e['concluido'] for e in treino['exercicios'])
                            gravada = status_bool(treino_data.get('conclusao', treino_data.get('treino_concluido')))
                            treino['conclusao'] = conclusao_real
                            if gravada is not conclusao_real and treino['cod_treino'] is not None:
                                try:
                                    escritas_orm.sincronizar_conclusao_treino(
                                        treino['cod_treino'], cod_aluno,
                                        conclusao_real,
                                        lambda: supabase.table('treino')
                                        .update({'conclusao': conclusao_real})
                                        .eq('cod_treino', treino['cod_treino'])
                                        .eq('cod_aluno', cod_aluno).execute())
                                except Exception:
                                    logger.exception('Erro ao sincronizar conclusao do treino %s', treino['cod_treino'])
                        treinos.append(treino)
        except Exception as e:
            _log_erro_api(f'Erro ao buscar treinos do aluno {cod_aluno}', e)
            messages.error(request, 'Nao foi possivel carregar os treinos agora.')

    try:
        if isinstance(_buscas['avaliacoes'], Exception):
            raise _buscas['avaliacoes']
        lista_avaliacoes = _buscas['avaliacoes'] or []
        if True:
            for item in lista_avaliacoes:
                avaliacao = SimpleNamespace(**item)
                if hasattr(avaliacao, 'data_avaliacao') and isinstance(avaliacao.data_avaliacao, str):
                    try:
                        avaliacao.data_avaliacao = datetime.strptime(avaliacao.data_avaliacao, '%Y-%m-%d').date()
                    except ValueError:
                        pass
                avaliacoes.append(avaliacao)

            avaliacoes = sorted(avaliacoes, key=lambda x: x.data_avaliacao, reverse=True)
            ultima_avaliacao = avaliacoes[0] if avaliacoes else None
    except Exception as e:
        _log_erro_api(f'Erro ao buscar avaliacoes do aluno {cod_aluno}', e)
        messages.error(request, 'Nao foi possivel carregar as avaliacoes agora.')

    # 🔥 Buscar pagamentos no Supabase
    try:
        pagamentos_resp = _buscas['pagamentos']
        if isinstance(pagamentos_resp, Exception):
            raise pagamentos_resp
        pagamentos = pagamentos_resp or []

        for pag in pagamentos:
            pag['valor_fmt'] = formatar_brl(pag.get('valor'))
            if 'criado_em' in pag and pag['criado_em']:
                pag['criado_em'] = parser.parse(pag['criado_em'])
    except Exception as e:
        logger.exception('Erro ao buscar pagamentos do aluno %s', cod_aluno)
        messages.error(request, 'Nao foi possivel carregar os pagamentos agora.')
        pagamentos = []

    # 🔍 Pega o último pagamento (se tiver)
    ultimo_pagamento = pagamentos[0] if pagamentos else None
    pix_pendente = next((pg for pg in pagamentos if str(pg.get('status') or '').lower() in ('pending','in_process') and pg.get('mp_payment_id')), None)

    # 🔥 Calcular progresso (peso e IMC)
    peso_diferenca = None
    peso_percentual = None
    imc_diferenca = None
    imc_percentual = None

    if len(avaliacoes) >= 2:
        atual = avaliacoes[0]
        anterior = avaliacoes[1]

        try:
            peso_diferenca = round(atual.peso - anterior.peso, 2)
            peso_percentual = round((peso_diferenca / anterior.peso) * 100, 2)

            imc_diferenca = round(atual.imc - anterior.imc, 2)
            imc_percentual = round((imc_diferenca / anterior.imc) * 100, 2)

        except (TypeError, ZeroDivisionError):
            peso_diferenca = None
            peso_percentual = None
            imc_diferenca = None
            imc_percentual = None

    # Extrair dados para gráfico
    meta = ultima_avaliacao.meta if ultima_avaliacao else None
    labels = [a.data_avaliacao.strftime('%d/%m') for a in avaliacoes if a.data_avaliacao]
    pesos = [a.peso for a in avaliacoes]
    imcs = [a.imc for a in avaliacoes]
    
    # 🔥 Contador decrescente do treino (dias restantes)
    dias_restantes_treino = None

    try:
        treino_ativo = None
        hoje = datetime.now().date()

        for treino in treinos:
            data_final = treino.get('data_final')
            if data_final:
                try:
                    data_final_convertida = datetime.strptime(data_final, '%Y-%m-%d').date()
                    if data_final_convertida >= hoje:
                        treino_ativo = treino
                        break
                except Exception:
                    continue

        if treino_ativo:
            data_final = datetime.strptime(treino_ativo.get('data_final'), '%Y-%m-%d').date()
            dias_restantes_treino = (data_final - hoje).days

    except Exception as e:
        dias_restantes_treino = None

    # 🔥 Treino do dia: o que começa hoje; senão o vigente hoje;
    # senão o mais recente, rotulado honestamente na tela.
    hoje = date.today()
    treino_hoje = None
    treino_hoje_eh_hoje = False
    for treino in treinos:
        if treino.get('data_inicio') == hoje:
            treino_hoje = treino
            treino_hoje_eh_hoje = True
            break
    if treino_hoje is None:
        for treino in treinos:
            inicio, fim = treino.get('data_inicio'), treino.get('data_final')
            if inicio and fim and inicio <= hoje <= fim:
                treino_hoje = treino
                treino_hoje_eh_hoje = True
                break
    if treino_hoje is None and treinos:
        treino_hoje = max(
            treinos,
            key=lambda t: t.get('data_inicio') or date.min)

    # 🔥 Contexto final
    contexto = {
        'cod_aluno': cod_aluno,
        'treinos': treinos,
        'treino_hoje': treino_hoje,
        'treino_hoje_eh_hoje': treino_hoje_eh_hoje,
        'aluno': aluno,
        'data_formatada': data_formatada,
        'ano': ano,
        'avaliacoes': avaliacoes,
        'ultima_avaliacao': ultima_avaliacao,
        'peso_diferenca': peso_diferenca,
        'peso_percentual': peso_percentual,
        'imc_diferenca': imc_diferenca,
        'imc_percentual': imc_percentual,
        'grafico_labels': labels,
        'grafico_pesos': pesos,
        'grafico_imcs': imcs,
        'meta_peso': meta,

        # 🔥 Pagamentos
        'pagamentos': pagamentos,
        'pix_pendente': pix_pendente,
        # O modal do QR nasce vazio: preencher com o ultimo pagamento
        # fazia um Pix antigo (valor/plano anteriores) parecer o novo,
        # inclusive junto da mensagem de erro de uma geracao que falhou.
        'qr_code': None,
        'qr_code_base64': None,
        'status': ultimo_pagamento.get('status') if ultimo_pagamento else None,
        'valor': None,
        # Plano vigente direto do banco, nao o valor do ultimo pagamento.
        **(_buscas['plano'] if not isinstance(_buscas['plano'], Exception) else {}),

        # 🔥 Dias restantes do treino
        'dias_restantes_treino': dias_restantes_treino,
    }

    return render(request, 'aluno/perfil.html', contexto)


def listar_treinos_do_aluno(request, cod_aluno):

    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    if request.method != "GET":
        return JsonResponse({"message": "Método não permitido."}, status=405)

    try:
        data = leituras_orm.treinos_do_aluno_com_exercicios(
            cod_aluno, lambda: _api_treinos_aluno(cod_aluno))
        return JsonResponse(data, safe=False)
    except Exception as erro:
        _log_erro_api(f'Erro ao consultar treinos do aluno {cod_aluno}', erro)
        return JsonResponse({"message": "Erro ao consultar treinos.", "erro": "Não foi possível consultar os treinos agora."}, status=400)

    
def _sincronizar_conclusao_treino(cod_aluno, cod_exercicio, status):
    """Grava treino.conclusao conforme os exercicios do treino.

    Marcar um exercicio nao conclui o treino sozinho: conclusao vira
    True apenas quando todos os exercicios daquele treino estao
    feitos, e volta a False se algum for desmarcado. Retorna o valor
    gravado, ou None se nao foi possivel sincronizar.
    """
    try:
        linha_ex = leituras_orm.exercicio_por_id(
            cod_exercicio,
            lambda: (supabase.table('exercicio')
                     .select('cod_exercicio, cod_treino, concluido, academia_id')
                     .eq('cod_exercicio', cod_exercicio)
                     .execute().data or [{}])[0] or {})
        linhas_ex = [linha_ex] if linha_ex else []
        if not linhas_ex:
            return None
        cod_treino = linha_ex.get('cod_treino')
        if cod_treino is None:
            return None

        exercicios = leituras_orm.exercicios_do_treino(
            cod_treino,
            lambda: supabase.table('exercicio')
            .select('cod_exercicio, concluido, academia_id')
            .eq('cod_treino', cod_treino).execute().data or [])
        if not exercicios:
            exercicios = linhas_ex

        # A API acabou de gravar este exercicio; usa o status pedido
        # para ele, sem depender de releitura imediata do banco.
        estados = []
        viu_atual = False
        for ex in exercicios:
            if str(ex.get('cod_exercicio')) == str(cod_exercicio):
                estados.append(bool(status))
                viu_atual = True
            else:
                estados.append(status_bool(ex.get('concluido')) is True)
        if not viu_atual:
            estados.append(bool(status))

        conclusao = bool(estados) and all(estados)
        escritas_orm.sincronizar_conclusao_treino(
            cod_treino, cod_aluno, conclusao,
            lambda: supabase.table('treino')
            .update({'conclusao': conclusao})
            .eq('cod_treino', cod_treino).eq('cod_aluno', cod_aluno)
            .execute())
        return conclusao
    except Exception:
        logger.exception('Erro ao sincronizar conclusao do treino do exercicio %s', cod_exercicio)
        return None


def atualizar_status(request, cod_exercicio, cod_aluno):

    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    if request.method == 'POST':
        status = request.POST.get('status') == 'on'  # Checkbox retorna 'on' se estiver marcado

        # Exercicio concluido pelo aluno e definitivo: nao desmarca.
        if not status:
            try:
                linha_atual = leituras_orm.exercicio_por_id(
                    cod_exercicio,
                    lambda: (supabase.table('exercicio')
                             .select('concluido, academia_id')
                             .eq('cod_exercicio', cod_exercicio)
                             .execute().data or [{}])[0] or {})
                linhas_atual = [linha_atual] if linha_atual else []
                if linhas_atual and status_bool(linhas_atual[0].get('concluido')) is True:
                    messages.info(request, 'Exercício já concluído. Conclusão não pode ser desmarcada.')
                    return redirect('perfil', cod_aluno=cod_aluno)
            except Exception:
                logger.exception('Erro ao conferir conclusao do exercicio %s', cod_exercicio)
            messages.info(request, 'Marque o exercício como feito para concluir.')
            return redirect('perfil', cod_aluno=cod_aluno)

        # Aluno so marca exercicio do proprio treino: conhecer o
        # codigo de um exercicio alheio nao basta.
        linha_exercicio = _linha('exercicio', 'cod_exercicio', cod_exercicio)
        linha_treino = _linha(
            'treino', 'cod_treino', linha_exercicio.get('cod_treino'))
        if str(linha_treino.get('cod_aluno')) != str(cod_aluno):
            return render(request, '403.html', status=403)
        if status_bool(linha_exercicio.get('concluido')) is True:
            messages.info(request, 'Exercício já concluído. Conclusão não pode ser desmarcada.')
            return redirect('perfil', cod_aluno=cod_aluno)

        def fallback_api():
            url_api = f"https://api-flask-academia.onrender.com/atualizar/exercicio/{cod_exercicio}"
            response = api.put(
                url_api, json={'concluido': True}, timeout=API_TIMEOUT)
            if response.status_code != 200:
                raise RuntimeError(_erro_api(
                    response, 'Não foi possível atualizar o exercício.'))
            return 1

        try:
            escritas_orm.marcar_exercicio_concluido(
                cod_exercicio, cod_aluno, fallback_api)
            conclusao = _sincronizar_conclusao_treino(cod_aluno, cod_exercicio, status)
            linha_aluno = _linha('aluno', 'cod_aluno', cod_aluno)
            nome_aluno = nome_completo(linha_aluno.get('nome'), linha_aluno.get('sobrenome')) or 'Aluno'
            if conclusao is True:
                _notificar(request, [('instrutor', linha_aluno.get('Cod_instrutor')), ('admin', None)],
                           'treino_concluido', 'Treino concluído',
                           f"{nome_aluno} concluiu todos os exercícios de um treino.",
                           'aluno', cod_aluno)
            else:
                _notificar(request, [('instrutor', linha_aluno.get('Cod_instrutor')), ('admin', None)],
                           'exercicio_concluido', 'Exercício concluído',
                           f"{nome_aluno} marcou um exercício como concluído.",
                           'aluno', cod_aluno)
            if conclusao is True:
                messages.success(request, 'Exercício feito. Treino concluído!')
            elif conclusao is False:
                messages.success(request, 'Status do exercício atualizado com sucesso!')
            else:
                messages.warning(request, 'Exercício atualizado, mas não foi possível sincronizar a conclusão do treino.')
        except Exception:
            logger.exception('Erro ao atualizar exercicio %s', cod_exercicio)
            messages.error(request, 'Nao foi possivel atualizar o exercicio agora. Tente de novo em alguns minutos.')

        return redirect('perfil', cod_aluno=cod_aluno)

    return render(request, 'aluno/perfil.html', {'cod_exercicio': cod_exercicio, 'cod_aluno': cod_aluno})



def cadastrar_aluno(request):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    if request.method == 'POST':
        aluno = {
            'nome': request.POST.get('nome'),
            'sobrenome': request.POST.get('sobrenome', ''),
            'documento': request.POST.get('cpf'),
            'email': request.POST.get('email'),
            'telefone': request.POST.get('telefone'),
            'Cod_instrutor': request.POST.get('Cod_instrutor'),
            'status': status_bool(request.POST.get('status')) is True,
            'data_nascimento': request.POST.get('data_nascimento'),
            'sexo': request.POST.get('sexo'),
            'Cod_plano': request.POST.get('plano')
        }
        if not (limpar_none(aluno['nome']) and limpar_none(aluno['email'])
                and str(aluno['Cod_instrutor'] or '').strip().isdigit()):
            messages.error(request, 'Informe nome, e-mail e instrutor do aluno.')
            return redirect('dashboard')

        if not _linha('instrutor', 'cod_instrutor',
                      aluno['Cod_instrutor']):
            messages.error(
                request, 'Instrutor fora da sua academia.')
            return redirect('dashboard')
        if str(aluno.get('Cod_plano') or '').strip().isdigit() \
                and not _linha('planos', 'id', aluno['Cod_plano']):
            messages.error(request, 'Plano fora da sua academia.')
            return redirect('dashboard')
        if aluno['status']:
            atingido, limite, plano = _limite_alunos_atingido(request)
            if atingido:
                messages.error(request, _mensagem_limite(limite, plano))
                return redirect('dashboard')

        def fallback_api(dados):
            response = api.post(
                'https://api-flask-academia.onrender.com/inserir/aluno',
                json=dados, timeout=API_TIMEOUT)
            if response.status_code != 201:
                raise RuntimeError(_erro_api(
                    response, 'Erro desconhecido ao cadastrar aluno.'))
            try:
                corpo = response.json() or {}
            except Exception:
                corpo = {}
            if isinstance(corpo, dict):
                return (corpo.get('cod_aluno') or corpo.get('id')
                        or (corpo.get('aluno') or {}).get('cod_aluno'))
            return None

        try:
            cod_aluno = escritas_orm.criar_aluno(aluno, fallback_api)
            messages.success(request, 'Aluno cadastrado com sucesso!')
            _notificar(request, [('instrutor', aluno.get('Cod_instrutor'))],
                       'aluno_novo', 'Novo aluno vinculado a você',
                       f"{nome_completo(aluno.get('nome'), aluno.get('sobrenome'))} foi cadastrado e vinculado a você.",
                       'aluno', cod_aluno)
        except IntegrityError:
            messages.error(request, 'Já existe aluno com este e-mail ou documento.')
        except Exception:
            logger.exception('Erro ao cadastrar aluno')
            messages.error(request, 'Nao foi possivel cadastrar o aluno agora. Tente de novo em alguns minutos.')

    return redirect('dashboard')

def graficos(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    try:
        alunos = leituras_orm.alunos(
            lambda: _api_dados(
                'https://api-flask-academia.onrender.com/listar/aluno'))
        ativos = sum(1 for aluno in alunos if status_bool(aluno.get('status')) is True)
        inativos = sum(1 for aluno in alunos if status_bool(aluno.get('status')) is False)
        labels = ['Ativos', 'Inativos']
        data = [ativos, inativos]
    except Exception:
        logger.exception('Erro ao buscar dados do grafico')
        labels = ['Ativos', 'Inativos']
        data = [0, 0]
    return render(request, 'aluno/dashboard.html', {
        'labels': labels,
        'data': data
    })

@login_required_custom
@never_cache
def dashboard(request):
    alunos = []
    dados_api = []
    mapa_instrutores = {}

    if not so_admin(request):
        return render(request, '403.html', status=403)

    # Buscas independentes em paralelo pelo ORM; API Flask/Supabase
    # so como fallback sem ORM ou em erro de leitura.
    _buscas = _paralelo(
        alunos=lambda: leituras_orm.alunos(
            lambda: _api_dados(
                'https://api-flask-academia.onrender.com/listar/aluno')),
        instrutores=lambda: leituras_orm.instrutores(
            lambda: _api_dados(
                'https://api-flask-academia.onrender.com/listar/instrutor')),
        pagamentos=_todos_pagamentos_dashboard,
        avaliacoes=lambda: leituras_orm.avaliacoes_cod_instrutor(
            lambda: supabase.table("avaliacao_fisica")
            .select("cod_instrutor, academia_id").limit(1000).execute().data or []),
        agenda=lambda: leituras_orm.aulas_experimentais(
            lambda: supabase.table("aulas_experimentais").select("*")
            .order("data_aula", desc=False).limit(20).execute().data or []),
        planos=consultar_planos_supabase,
    )

    try:
        if isinstance(_buscas['alunos'], Exception):
            raise _buscas['alunos']
        dados_api = _buscas['alunos'] or []
    except Exception as e:
        dados_api = []
        _log_erro_api('Erro ao listar alunos', e)
        messages.error(request, 'Nao foi possivel carregar os alunos agora.')

    instrutores = []
    try:
        if isinstance(_buscas['instrutores'], Exception):
            raise _buscas['instrutores']
        instrutores = _buscas['instrutores'] or []
        # No fallback a API nao devolve email/status: completar da
        # tabela, senao todo instrutor aparece Inativo/sem e-mail e
        # salvar a edicao apagava os dois. Pelo ORM ja vem completo.
        linhas_instrutor = _linhas_supabase(
            'instrutor', 'cod_instrutor',
            [i.get('cod_instrutor') for i in instrutores])
        for instrutor in instrutores:
            _completar(instrutor, linhas_instrutor.get(instrutor.get('cod_instrutor')),
                       ('email', 'status', 'foto', 'foto_url'))
            instrutor['email'] = limpar_none(instrutor.get('email'))
            instrutor['foto_url'] = _foto_url(instrutor)
            instrutor['status'] = status_bool(instrutor.get('status'))
        mapa_instrutores = {
            instrutor['cod_instrutor']: instrutor['nome']
            for instrutor in instrutores
            if instrutor.get('cod_instrutor') is not None
        }
    except Exception as e:
        _log_erro_api('Erro ao listar instrutores', e)
        messages.error(request, 'Nao foi possivel carregar os instrutores agora.')

    # --- Processa os alunos ---
    total_inativos = 0
    total_ativos = 0

    # /listar/aluno nao devolve Cod_plano/foto: completar da tabela,
    # senao o Editar sempre mostra "Sem plano".
    linhas_aluno = _linhas_supabase(
        'aluno', 'cod_aluno', [a.get('cod_aluno') for a in dados_api])
    for aluno in dados_api:
        _completar(aluno, linhas_aluno.get(aluno.get('cod_aluno')),
                   ('Cod_plano', 'foto', 'foto_url', 'documento', 'status'))
        aluno['foto_url'] = _foto_url(aluno)
        status = status_texto(aluno.get('status'))
        aluno['status'] = status

        # Null/vazio/desconhecido nao conta como ativo nem inativo.
        if status == 'Ativo':
            total_ativos += 1
        elif status == 'Inativo':
            total_inativos += 1

        aluno['nome'] = limpar_none(aluno.get('nome'))
        aluno['sobrenome'] = limpar_none(aluno.get('sobrenome'))
        aluno['documento'] = limpar_none(aluno.get('documento') or aluno.get('cpf'))
        cod_instrutor = aluno.get('Cod_instrutor')
        aluno['nome_instrutor'] = mapa_instrutores.get(cod_instrutor, 'Não atribuído')

        alunos.append(aluno)

    total_alunos = len(alunos)
    total_instrutores = len(instrutores)

    # --- Pagamentos reais (tabela pagamentos) ---
    pagamentos_recentes = []
    faturamento_aprovado = 0
    faturamento_pendente = 0
    qtd_aprovados = 0
    qtd_pendentes = 0
    try:
        resp_pag = _buscas['pagamentos']
        if isinstance(resp_pag, Exception):
            raise resp_pag
        todos_pagamentos = resp_pag or []
        pagamentos_recentes = todos_pagamentos[:50]
        for pag in todos_pagamentos:
            valor_pag = float(pag.get('valor') or 0)
            status_pag = str(pag.get('status') or '').lower()
            if status_pag in ('approved', 'aprovado'):
                faturamento_aprovado += valor_pag
                qtd_aprovados += 1
            elif status_pag in ('pending', 'pendente', 'in_process'):
                faturamento_pendente += valor_pag
                qtd_pendentes += 1
    except Exception:
        pagamentos_recentes = []

    soma_valores = faturamento_aprovado
    ultimo_valor_pago = float(pagamentos_recentes[0].get('valor') or 0) if pagamentos_recentes else 0

    # --- Carga de alunos por instrutor ---
    carga = {}
    for aluno in alunos:
        cod = aluno.get('Cod_instrutor')
        if cod is not None:
            carga[cod] = carga.get(cod, 0) + 1
    for instrutor in instrutores:
        instrutor['total_alunos'] = carga.get(instrutor.get('cod_instrutor'), 0)
    instrutor_menor_carga = min(instrutores, key=lambda i: i.get('total_alunos', 0), default=None)

    # --- Avaliações por instrutor (relatório) ---
    avaliacoes_por_instrutor = {}
    try:
        resp_aval = _buscas['avaliacoes']
        if isinstance(resp_aval, Exception):
            raise resp_aval
        for aval in (resp_aval or []):
            cod = aval.get('cod_instrutor')
            if cod is not None:
                avaliacoes_por_instrutor[cod] = avaliacoes_por_instrutor.get(cod, 0) + 1
    except Exception:
        avaliacoes_por_instrutor = {}
    for instrutor in instrutores:
        instrutor['total_avaliacoes'] = avaliacoes_por_instrutor.get(instrutor.get('cod_instrutor'), 0)

    # --- Agenda de aulas experimentais (tabela nova, pode ainda não existir) ---
    aulas_experimentais = []
    agenda_disponivel = True
    try:
        resp_agenda = _buscas['agenda']
        if isinstance(resp_agenda, Exception):
            raise resp_agenda
        aulas_experimentais = resp_agenda or []
    except Exception:
        agenda_disponivel = False
        aulas_experimentais = []

    planos = _buscas['planos'] if not isinstance(_buscas['planos'], Exception) else []
    aulas_experimentais, aulas_detalhes = _preparar_aulas_experimentais(
        aulas_experimentais, mapa_instrutores, planos)
    return render(request, 'aluno/dashboard.html', {
        'alunos': alunos,
        'total_alunos': total_alunos,
        'total_instrutores': total_instrutores,
        'total_inativos': total_inativos,
        'total_ativos': total_ativos,
        'instrutores': instrutores,
        'instrutores_carga': sorted(instrutores, key=lambda i: i.get('total_alunos', 0), reverse=True),
        'instrutor_menor_carga': instrutor_menor_carga,
        'soma_valores': soma_valores,
        'ultimo_pagamento': ultimo_valor_pago,
        'planos': planos,
        'pagamentos_recentes': pagamentos_recentes,
        'faturamento_aprovado': faturamento_aprovado,
        'faturamento_pendente': faturamento_pendente,
        'qtd_aprovados': qtd_aprovados,
        'qtd_pendentes': qtd_pendentes,
        'aulas_experimentais': aulas_experimentais,
        'aulas_experimentais_detalhes': aulas_detalhes,
        'agenda_disponivel': agenda_disponivel,
        # Erro no modal de convite reabre com o e-mail digitado.
        'convite_reabrir': request.session.pop(
            'convite_primeiro_acesso_erro', None),
    })
    
def cadastrar_instrutor(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    nome = (request.POST.get('nome') or '').strip()
    if not nome:
        messages.error(request, 'Informe o nome do instrutor.')
        return redirect('dashboard')
    def fallback_supabase(dados):
        resp_novo = supabase.table("instrutor").insert(dados).execute()
        return ((resp_novo.data or [{}])[0] or {}).get('cod_instrutor')

    try:
        novo_cod = escritas_orm.criar_instrutor({
            "nome": nome,
            "num_confef": request.POST.get('num_confef'),
            "telefone": request.POST.get('telefone'),
            "funcao": request.POST.get('funcao'),
            "email": request.POST.get('email'),
            "status": True,
        }, fallback_supabase)
        messages.success(request, 'Instrutor cadastrado com sucesso!')
        _notificar(request, [('instrutor', novo_cod)], 'instrutor_novo',
                   'Bem-vindo à equipe',
                   'Seu cadastro de instrutor foi criado pela administração.',
                   'instrutor', novo_cod)
    except IntegrityError:
        messages.error(request, 'Já existe instrutor com estes dados (Confef, nome e telefone).')
    except Exception as e:
        logger.exception('Erro ao cadastrar instrutor')
        messages.error(request, 'Nao foi possivel cadastrar o instrutor agora. Tente de novo em alguns minutos.')
    return redirect('dashboard')

def gerenciar_plano(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    nome = (request.POST.get('nome') or '').strip()
    try:
        valor_mensal = float((request.POST.get('valor_mensal') or '0').replace(',', '.'))
        matricula = float((request.POST.get('matricula') or '0').replace(',', '.'))
    except ValueError:
        messages.error(request, 'Valor do plano inválido.')
        return redirect('dashboard')
    if not nome or valor_mensal <= 0:
        messages.error(request, 'Informe nome e valor mensal do plano.')
        return redirect('dashboard')
    dados = {"nome": nome, "valor_mensal": valor_mensal, "matricula": matricula}
    plano_id = request.POST.get('plano_id')
    try:
        if plano_id and not _linha('planos', 'id', plano_id):
            return render(request, '403.html', status=403)
        if plano_id:
            escritas_orm.salvar_plano(
                dados, plano_id,
                lambda dados_supabase: supabase.table("planos")
                .update(dados_supabase).eq("id", int(plano_id)).execute())
            messages.success(request, 'Plano atualizado com sucesso!')
            try:
                codigos = leituras_orm.codigos_alunos_do_plano(
                    int(plano_id),
                    lambda: [a.get('cod_aluno') for a in (
                        supabase.table('aluno').select('cod_aluno, academia_id')
                        .eq('Cod_plano', int(plano_id)).limit(500)
                        .execute().data or [])])
                _notificar(request,
                           [('aluno', codigo) for codigo in codigos],
                           'plano_editado', 'Seu plano foi atualizado',
                           f"O plano {nome} agora custa R$ {valor_mensal:.2f} por mês.",
                           'plano', int(plano_id))
            except Exception:
                logger.exception('Falha ao notificar alunos do plano %s', plano_id)
        else:
            escritas_orm.salvar_plano(
                dados, None,
                lambda dados_supabase: supabase.table("planos")
                .insert(dados_supabase).execute())
            messages.success(request, 'Plano criado com sucesso!')
    except Exception as e:
        logger.exception('Erro ao salvar plano')
        messages.error(request, 'Nao foi possivel salvar o plano agora. Tente de novo em alguns minutos.')
    return redirect('dashboard')

def agendar_aula_experimental(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    if not _modulo_ativo(request, 'aulas_experimentais'):
        messages.error(
            request,
            'Aulas experimentais estão desativadas nesta academia.')
        return redirect('dashboard')
    nome = (request.POST.get('nome') or '').strip()
    cod_instrutor = request.POST.get('cod_instrutor')
    data_aula = request.POST.get('data_aula')
    hora_aula = request.POST.get('hora_aula')
    if not (nome and cod_instrutor and data_aula and hora_aula):
        messages.error(request, 'Preencha nome, instrutor, data e horário da aula experimental.')
        return redirect('dashboard')
    if not _linha('instrutor', 'cod_instrutor', cod_instrutor):
        messages.error(request, 'Instrutor fora da sua academia.')
        return redirect('dashboard')
    if request.POST.get('cod_plano_interesse') and not _linha(
            'planos', 'id', request.POST['cod_plano_interesse']):
        messages.error(request, 'Plano fora da sua academia.')
        return redirect('dashboard')
    try:
        escritas_orm.agendar_aula_experimental({
            "nome": nome,
            "email": request.POST.get('email') or None,
            "telefone": request.POST.get('telefone') or None,
            "tipo": request.POST.get('tipo') or 'visitante',
            "cod_plano_interesse": int(request.POST['cod_plano_interesse']) if request.POST.get('cod_plano_interesse') else None,
            "cod_instrutor": int(cod_instrutor),
            "data_aula": data_aula,
            "hora_aula": hora_aula,
            "objetivo": request.POST.get('objetivo') or None,
            "observacoes": request.POST.get('observacoes') or None,
            "status": "agendada",
        }, lambda dados_supabase: supabase.table("aulas_experimentais")
            .insert(dados_supabase).execute())
        messages.success(request, 'Aula experimental agendada com sucesso!')
        _notificar(request, [('instrutor', int(cod_instrutor))],
                   'aula_experimental', 'Aula experimental agendada para você',
                   f"{nome} tem aula experimental em {data_aula} às {hora_aula} com você.",
                   'aula_experimental', None)
    except Exception:
        messages.error(request, 'Não foi possível agendar a aula experimental agora. Tente de novo em alguns minutos.')
    return redirect('dashboard')

def relatorio_csv(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if not _modulo_ativo(request, 'relatorios_pdf'):
        messages.error(
            request, 'Relatórios estão desativados nesta academia.')
        return redirect('dashboard')
    try:
        alunos = leituras_orm.alunos(
            lambda: _api_dados(
                'https://api-flask-academia.onrender.com/listar/aluno'))
    except Exception:
        alunos = []
    try:
        instrutores = leituras_orm.instrutores(
            lambda: _api_dados(
                'https://api-flask-academia.onrender.com/listar/instrutor'))
    except Exception:
        instrutores = []
    mapa = {i.get('cod_instrutor'): i.get('nome') for i in instrutores}
    carga = {}
    for aluno in alunos:
        cod = aluno.get('Cod_instrutor')
        if cod is not None:
            carga[cod] = carga.get(cod, 0) + 1
    pagamentos = []
    try:
        pagamentos = leituras_orm.pagamentos_recentes(
            500,
            lambda: supabase.table("pagamentos").select("*")
            .order("criado_em", desc=True).limit(500).execute().data or [])
    except Exception:
        pagamentos = []
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="relatorio-academia.csv"'
    writer = csv.writer(response, delimiter=';')
    writer.writerow(['Relatório da academia', date.today().isoformat()])
    writer.writerow([])
    writer.writerow(['Instrutor', 'Alunos vinculados'])
    for instrutor in instrutores:
        writer.writerow([instrutor.get('nome'), carga.get(instrutor.get('cod_instrutor'), 0)])
    writer.writerow([])
    writer.writerow(['Aluno', 'Email', 'Telefone', 'Status', 'Instrutor'])
    for aluno in alunos:
        writer.writerow([aluno.get('nome'), aluno.get('email'), aluno.get('telefone'),
                         status_texto(aluno.get('status')),
                         mapa.get(aluno.get('Cod_instrutor'), 'Não atribuído')])
    writer.writerow([])
    writer.writerow(['Pagamento', 'Aluno (código)', 'Valor', 'Status', 'Criado em'])
    for pag in pagamentos:
        writer.writerow([pag.get('mp_payment_id'), pag.get('aluno'), pag.get('valor'),
                         pag.get('status'), pag.get('criado_em')])
    return response


def buscar_global(request):
    # Busca/filtros vivem no card Alunos da dashboard do admin.
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return redirect('dashboard')

def filtrar_alunos(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return redirect('dashboard')

    
def logout_view(request):
    request.session.flush()
    return redirect('login')

def _vinculo_admin(user_id):
    """Vinculo admin ativo do usuario, ou None.

    Sem a tabela de vinculo (migration 0004 nao aplicada) ou com
    erro de leitura, devolve None e o login segue o caminho legado
    (superusuario/instrutor/aluno), sem quebrar conta existente.
    """
    from django.db import DatabaseError

    from . import convites as _convites
    from .models_plataforma import VinculoAcademia

    try:
        return VinculoAcademia.ativo_do_usuario(
            user_id, papel='admin', using=_convites.alias())
    except (DatabaseError, ValueError, TypeError):
        return None

def _academia_operante(academia_id):
    """True sem academia (legado) ou academia trial/ativa."""
    if not academia_id:
        return True
    from .models_plataforma import Academia

    try:
        academia = (Academia.objects.using(convites.alias())
                    .filter(pk=academia_id).first())
    except DatabaseError:
        return False
    return academia is not None and academia.operante


def _sessao_tenant(request, registro):
    academia_id = (registro or {}).get('academia_id')
    if academia_id:
        request.session['academia_id'] = academia_id
        from .models_plataforma import Academia

        try:
            academia = (Academia.objects.using(convites.alias())
                        .filter(pk=academia_id).first())
        except DatabaseError:
            academia = None
        if academia is not None:
            request.session['academia_nome'] = academia.nome


def login_view(request):
    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        password = request.POST.get('password') or ''

        if _login_bloqueado(request, username):
            request.session.flush()
            return render(request, 'accounts/login.html', {'error': LOGIN_BLOQUEIO}, status=429)

        try:
            # Buscar usuario: ORM quando configurado, senao Supabase.
            user = leituras_orm.usuario_por_username(
                username,
                lambda: (supabase.table("auth_user").select("*")
                         .eq("username", username).execute().data or [{}])[0] or {})

            if user:
                if not _conta_ativa(user):
                    _login_registrar_falha(request, username)
                    request.session.flush()
                    return render(request, 'accounts/login.html', {'error': LOGIN_ERRO_GENERICO})
                stored_password_hash = user['password']

                senha_ok = check_password(password, stored_password_hash)
                if not senha_ok and len(stored_password_hash) == 64:
                    # Hash antigo em SHA-256 puro: confere e migra para hash forte
                    if hmac.compare_digest(
                        hashlib.sha256(password.encode()).hexdigest(),
                        stored_password_hash,
                    ):
                        senha_ok = True
                        novo_hash = make_password(password)
                        escritas_orm.atualizar_senha_usuario(
                            user['id'], novo_hash,
                            lambda: supabase.table("auth_user").update(
                                {"password": novo_hash}
                            ).eq("id", user['id']).execute())

                if senha_ok and autenticacao.eh_dono_plataforma(username):
                    # Conta do dono da plataforma e separada: nao entra
                    # pelo login da academia, nem como admin. Mesma
                    # mensagem unica, sem enumerar.
                    _login_registrar_falha(request, username)
                    request.session.flush()
                    return render(request, 'accounts/login.html', {'error': LOGIN_ERRO_GENERICO})

                if senha_ok:
                    # Admin vinculado pelo aceite do convite: conta
                    # comum, sem superusuario, amarrada a academia.
                    # Academia suspensa/cancelada nao opera.
                    vinculo = _vinculo_admin(user['id'])
                    if vinculo is not None:
                        academia = vinculo.academia
                        if not academia.operante:
                            _login_registrar_falha(request, username)
                            request.session.flush()
                            estado = ('suspensa' if academia.status
                                      == 'suspensa' else 'cancelada')
                            return render(
                                request, 'accounts/login.html',
                                {'error': f"A academia {academia.nome} "
                                          f"está {estado} no momento. "
                                          "Fale com o dono da "
                                          "plataforma."})
                        _login_limpar_falhas(request, username)
                        request.session.flush()
                        request.session['username'] = user['username']
                        request.session['user_id'] = user['id']
                        request.session['papel'] = 'admin'
                        request.session['academia_id'] = academia.pk
                        request.session['academia_nome'] = academia.nome
                        return redirect('dashboard')

                    _login_limpar_falhas(request, username)
                    request.session.flush()
                    # Salvar dados na sessão
                    request.session['username'] = user['username']
                    request.session['user_id'] = user['id']

                    # Verifica se é superusuário
                    if user.get('is_superuser', False):
                        request.session['papel'] = 'admin'
                        return redirect('dashboard')

                    # Verifica se é instrutor: o registro vinculado
                    # define codigo e tenant da sessao (B01).
                    registro_instrutor = leituras_orm.registro_por_id_auth(
                        'instrutor', user['id'],
                        lambda: (supabase.table("instrutor")
                                 .select("*")
                                 .eq("ID_auth", user['id'])
                                 .execute().data or [{}])[0] or {})
                    cod_instrutor = registro_instrutor.get(
                        'cod_instrutor')
                    if cod_instrutor and status_bool(
                            registro_instrutor.get('status')) is False:
                        cod_instrutor = None

                    if cod_instrutor:
                        if not _academia_operante(
                                registro_instrutor.get('academia_id')):
                            request.session.flush()
                            return render(
                                request, 'accounts/login.html',
                                {'error': 'A academia está suspensa '
                                          'ou cancelada no momento. '
                                          'Fale com a administração.'})
                        request.session['papel'] = 'instrutor'
                        request.session['cod_instrutor'] = cod_instrutor
                        _sessao_tenant(request, registro_instrutor)
                        return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

                    # Verifica se é aluno: registro define tenant.
                    registro_aluno = leituras_orm.registro_por_id_auth(
                        'aluno', user['id'],
                        lambda: (supabase.table("aluno")
                                 .select("*")
                                 .eq("ID_auth", user['id'])
                                 .execute().data or [{}])[0] or {})
                    cod_aluno = registro_aluno.get('cod_aluno')
                    if cod_aluno and status_bool(
                            registro_aluno.get('status')) is False:
                        cod_aluno = None

                    if cod_aluno:
                        if not _academia_operante(
                                registro_aluno.get('academia_id')):
                            request.session.flush()
                            return render(
                                request, 'accounts/login.html',
                                {'error': 'A academia está suspensa '
                                          'ou cancelada no momento. '
                                          'Fale com a administração.'})
                        request.session['papel'] = 'aluno'
                        request.session['cod_aluno'] = cod_aluno
                        _sessao_tenant(request, registro_aluno)
                        return redirect('perfil', cod_aluno=cod_aluno)

                    request.session.flush()
                    messages.error(request, "Usuário autenticado, mas não vinculado como aluno ou instrutor.")
                    return redirect('login')

                else:
                    _login_registrar_falha(request, username)
                    request.session.flush()
                    return render(request, 'accounts/login.html', {'error': LOGIN_ERRO_GENERICO})
            else:
                _login_registrar_falha(request, username)
                request.session.flush()
                return render(request, 'accounts/login.html', {'error': LOGIN_ERRO_GENERICO})

        except Exception as e:
            logger.exception('Erro inesperado no login')
            return render(request, 'accounts/login.html', {'error': 'Nao foi possivel entrar agora. Tente de novo em alguns minutos.'})

    return render(request, 'accounts/login.html')

##################instrutor########################
# URL base da API Flask hospedada no Render
BASE_URL = 'https://api-flask-academia.onrender.com'

def obter_nome_instrutor(data):
    """Extrai o nome do instrutor, tentando vários formatos conhecidos."""
    try:
        nome = (
            (data.get('instrutor') or {}).get('nome') or
            (data.get('instrutor') or {}).get('nome_instrutor') or
            data.get('instrutor_nome') or
            data.get('nome_instrutor')
        )
        if not nome:
            logger.warning('Nome do instrutor nao encontrado na resposta da API')
            return 'Nome não disponível'
        return nome
    except Exception as e:
        logger.exception('Erro ao obter nome do instrutor')
        return 'Nome não disponível'


@never_cache
def dashboard_instrutor(request, cod_instrutor=None):
    if cod_instrutor is None:
        cod_instrutor = request.session.get('cod_instrutor')
        if cod_instrutor is None:
            return render(request, '403.html', status=403)
        return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)
    dia = _hoje_sp().strftime('%d/%m/%Y')
    hoje = _hoje_sp()

    if not pode_ver_instrutor(request, cod_instrutor):
        return render(request, '403.html', status=403)

    def _treinos_instrutor_fallback():
        for colunas in (
                'cod_treino, tipo_treino, data_inicio, cod_aluno, criado_em',
                'cod_treino, tipo_treino, data_inicio, cod_aluno'):
            try:
                resp = supabase.table('treino').select(colunas) \
                    .eq('cod_instrutor', cod_instrutor) \
                    .order('data_inicio', desc=True).execute()
                if getattr(resp, 'error', None):
                    raise RuntimeError(str(resp.error))
                return resp.data or []
            except Exception:
                continue
        return []

    def _treinos_instrutor():
        linhas = leituras_orm.treinos_do_instrutor(
            cod_instrutor, _treinos_instrutor_fallback)
        fonte = ('criado_em' if any(t.get('criado_em') for t in linhas)
                 else 'data_inicio')
        return linhas, fonte

    def _avaliacoes_instrutor():
        return leituras_orm.avaliacoes_do_instrutor(
            cod_instrutor,
            lambda: supabase.table('avaliacao_fisica')
            .select('id, data_avaliacao, cod_aluno, academia_id')
            .eq('cod_instrutor', cod_instrutor)
            .order('data_avaliacao', desc=True).execute().data or [])

    # Buscas independentes em paralelo. O nome do instrutor vem da
    # tabela (1 linha), nao mais da lista inteira da API no Render.
    _buscas = _paralelo(
        alunos=lambda: leituras_orm.alunos_do_instrutor(
            cod_instrutor,
            lambda: _api_dados(
                f'{BASE_URL}/alunos/do/instrutor/{cod_instrutor}',
                chave='alunos', vazio_404=True)),
        instrutor=lambda: _linhas_supabase('instrutor', 'cod_instrutor', [cod_instrutor]),
        treinos=_treinos_instrutor,
        avaliacoes=_avaliacoes_instrutor,
        agenda=lambda: leituras_orm.aulas_experimentais(
            lambda: supabase.table('aulas_experimentais').select('*')
            .eq('cod_instrutor', cod_instrutor)
            .order('data_aula', desc=False).order('hora_aula', desc=False)
            .limit(20).execute().data or [],
            cod_instrutor=cod_instrutor),
        planos=consultar_planos_supabase,
    )

    try:
        if isinstance(_buscas['alunos'], Exception):
            raise _buscas['alunos']
        alunos = _buscas['alunos'] or []
    except Exception as e:
        _log_erro_api(f'Erro ao buscar alunos do instrutor {cod_instrutor}', e)
        return render(request, 'instrutor/dashboard.html', {
            'cod_instrutor': cod_instrutor,
            'instrutor_nome': 'Nome não disponível',
            'alunos': [], 'dia': dia, 'year': datetime.now().year,
            'treino_count': 0, 'avaliacao_count': 0,
            'ultimos_treinos': [], 'ultimas_avaliacoes': [],
            'mapa_alunos': {}, 'alunos_ids': [], 'avaliacoes_mes': 0,
            'alunos_ativos': 0, 'alunos_inativos': 0,
            'treinos_semana_labels': [], 'treinos_semana_valores': [],
            'treinos_semana_fonte': 'data_inicio',
            'hoje_iso': hoje.isoformat(),
            'aulas_experimentais': [], 'aulas_experimentais_detalhes': [],
            'agenda_disponivel': False,
            'error': 'Erro ao carregar seus alunos agora.',
        })

    # Completar status/foto/documento e ultimo treino em paralelo.
    ids_alunos = [a.get('cod_aluno') for a in alunos if a.get('cod_aluno') is not None]
    def _ultimos_por_aluno():
        if not ids_alunos:
            return {}
        linhas = leituras_orm.ultimos_treinos_dos_alunos(
            ids_alunos,
            lambda: supabase.table('treino')
            .select('cod_aluno, data_inicio, tipo_treino, academia_id')
            .in_('cod_aluno', ids_alunos)
            .order('data_inicio', desc=True).execute().data or [])
        mapa = {}
        for linha in linhas:
            cod = linha.get('cod_aluno')
            if cod not in mapa:
                quando = str(linha.get('data_inicio') or '')[:10]
                try:
                    quando = datetime.strptime(quando, '%Y-%m-%d').strftime('%d/%m/%Y')
                except ValueError:
                    pass
                tipo = limpar_none(linha.get('tipo_treino'))
                mapa[cod] = f"{tipo} · {quando}".strip(' ·')
        return mapa
    _extras = _paralelo(
        linhas=lambda: _linhas_supabase('aluno', 'cod_aluno', ids_alunos),
        ultimos=_ultimos_por_aluno,
    )
    linhas_aluno = _extras['linhas'] if not isinstance(_extras['linhas'], Exception) else {}
    ultimo_treino_por_aluno = _extras['ultimos'] if not isinstance(_extras['ultimos'], Exception) else {}
    for aluno in alunos:
        _completar(aluno, linhas_aluno.get(aluno.get('cod_aluno')),
                   ('status', 'foto', 'foto_url', 'documento', 'email', 'telefone'))
        aluno['status'] = status_texto(aluno.get('status'))
        aluno['cpf'] = limpar_none(aluno.get('documento') or aluno.get('cpf'))
        aluno['foto_url'] = _foto_url(aluno)
        aluno['ultimo_treino'] = ultimo_treino_por_aluno.get(aluno.get('cod_aluno'), '')

    mapa_alunos = {a['cod_aluno']: a['nome'] for a in alunos if a.get('cod_aluno') is not None}
    linha_instrutor = {}
    if not isinstance(_buscas['instrutor'], Exception):
        linha_instrutor = (_buscas['instrutor'] or {}).get(cod_instrutor) or \
            (_buscas['instrutor'] or {}).get(str(cod_instrutor)) or {}
    instrutor_nome = limpar_none(linha_instrutor.get('nome')) or 'Nome não disponível'

    treinos_todos, fonte_semana = (_buscas['treinos']
        if not isinstance(_buscas['treinos'], Exception) else ([], 'data_inicio'))
    avaliacoes_todas = (_buscas['avaliacoes']
        if not isinstance(_buscas['avaliacoes'], Exception) else [])

    inicio_semana = hoje - timedelta(days=6)
    por_dia = {}
    for treino in treinos_todos:
        dia_treino = _dia_criacao_treino(treino)
        if dia_treino and inicio_semana <= dia_treino <= hoje:
            por_dia[dia_treino] = por_dia.get(dia_treino, 0) + 1
    labels, valores = [], []
    for i in range(6, -1, -1):
        dia_ref = hoje - timedelta(days=i)
        labels.append(dia_ref.strftime('%d/%m'))
        valores.append(por_dia.get(dia_ref, 0))

    inicio_mes = hoje.replace(day=1)
    avaliacoes_mes = sum(
        1 for a in avaliacoes_todas
        if (_parse_data(a.get('data_avaliacao')) or date.min) >= inicio_mes)

    # Agenda do proprio instrutor: so as aulas dele (eq cod_instrutor).
    aulas_experimentais = []
    agenda_disponivel = True
    try:
        resp_agenda = _buscas['agenda']
        if isinstance(resp_agenda, Exception):
            raise resp_agenda
        aulas_experimentais = resp_agenda or []
    except Exception:
        agenda_disponivel = False
        aulas_experimentais = []
    planos_agenda = _buscas['planos'] if not isinstance(_buscas.get('planos'), Exception) else []
    aulas_experimentais, aulas_detalhes = _preparar_aulas_experimentais(
        aulas_experimentais, {cod_instrutor: instrutor_nome}, planos_agenda)

    context = {
        'cod_instrutor': cod_instrutor,
        'instrutor_nome': instrutor_nome,
        'alunos': alunos,
        'dia': dia,
        'year': datetime.now().year,
        'treino_count': len(treinos_todos),
        'avaliacao_count': len(avaliacoes_todas),
        'avaliacoes_mes': avaliacoes_mes,
        'alunos_ativos': sum(1 for a in alunos if a.get('status') == 'Ativo'),
        'alunos_inativos': sum(1 for a in alunos if a.get('status') == 'Inativo'),
        'treinos_semana_labels': labels,
        'treinos_semana_valores': valores,
        'treinos_semana_fonte': fonte_semana,
        'hoje_iso': hoje.isoformat(),
        'ultimos_treinos': treinos_todos[:5],
        'ultimas_avaliacoes': avaliacoes_todas[:5],
        'mapa_alunos': mapa_alunos,
        'alunos_ids': list(mapa_alunos.keys()),
        'aulas_experimentais': aulas_experimentais,
        'aulas_experimentais_detalhes': aulas_detalhes,
        'agenda_disponivel': agenda_disponivel,
    }
    return render(request, 'instrutor/dashboard.html', context)

def salvar_avaliacao(request, cod_instrutor):

    if not pode_ver_instrutor(request, cod_instrutor):
        return render(request, '403.html', status=403)

    if request.method == 'POST':
        try:
            cod_aluno = request.POST.get('cod_aluno')
            data_avaliacao = request.POST.get('data_avaliacao')
            peso = request.POST.get('peso')
            altura = request.POST.get('altura')
            imc = request.POST.get('imc')
            meta = request.POST.get('meta')
            observacoes = request.POST.get('observacoes', '')

            if not (cod_aluno and data_avaliacao and peso and altura and imc):
                messages.error(request, 'Preencha todos os campos obrigatórios.')
                return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

            if not aluno_do_instrutor(request, int(cod_aluno)):
                return render(request, '403.html', status=403)

            try:
                avaliacao = {
                    "cod_aluno": int(cod_aluno),
                    "cod_instrutor": int(cod_instrutor),
                    "data_avaliacao": data_avaliacao,
                    "peso": float(peso),
                    "altura": float(altura),
                    "imc": float(imc),
                    # Meta e opcional no formulario: vazia vai como None,
                    # nunca float('') estourando erro cru na tela.
                    "meta": float(meta) if str(meta or '').strip() else None,
                    "observacoes": observacoes
                }
            except (TypeError, ValueError):
                messages.error(request, 'Confira os números da avaliação (peso, altura, IMC e meta).')
                return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

            if avaliacao["peso"] <= 0 or avaliacao["altura"] <= 0:
                messages.error(request, 'Peso e altura precisam ser maiores que zero.')
                return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

            def fallback_api(dados):
                # A rota antiga recebe o instrutor na URL, nao no corpo.
                corpo = {chave: valor for chave, valor in dados.items()
                         if chave != "cod_instrutor"}
                url = f"https://api-flask-academia.onrender.com/avaliacao/do/instrutor/{cod_instrutor}"
                response = api.post(url, json=corpo, timeout=API_TIMEOUT)
                if response.status_code != 201:
                    raise RuntimeError(_erro_api(
                        response, 'Não foi possível salvar a avaliação.'))
                return None

            escritas_orm.salvar_avaliacao(avaliacao, fallback_api)
            messages.success(request, 'Avaliação salva com sucesso!')
            _notificar(request, [('aluno', int(cod_aluno)), ('admin', None)],
                       'avaliacao_nova', 'Nova avaliação física registrada',
                       'Sua avaliação física foi registrada. Confira sua evolução no perfil.',
                       'aluno', int(cod_aluno))
        except Exception:
            logger.exception('Erro inesperado ao salvar avaliacao')
            messages.error(request, 'Erro inesperado ao salvar a avaliação. Tente novamente.')

        return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

    messages.error(request, 'Método não permitido.')
    return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)

def listar_avaliacoes(request, cod_aluno):

    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)
    try:
        lista_avaliacoes = leituras_orm.avaliacoes_do_aluno(
            cod_aluno,
            lambda: _api_dados(
                f'https://api-flask-academia.onrender.com/avaliacoes/do/aluno/{cod_aluno}',
                chave='avaliacoes', vazio_404=True))
        avaliacoes = []
        for item in lista_avaliacoes or []:
            avaliacao = SimpleNamespace(**item)
            if hasattr(avaliacao, 'data_avaliacao') and isinstance(avaliacao.data_avaliacao, str):
                try:
                    avaliacao.data_avaliacao = datetime.strptime(avaliacao.data_avaliacao, '%Y-%m-%d').date()
                except ValueError:
                    pass
            avaliacoes.append(avaliacao)
        avaliacoes = sorted(
            avaliacoes, key=lambda x: x.data_avaliacao, reverse=True)
        request.session['avaliacoes'] = [
            {
                'data_avaliacao': str(av.data_avaliacao),
                'peso': av.peso,
                'altura': av.altura,
                'imc': av.imc,
                'cod_instrutor': av.cod_instrutor,
                'cod_aluno': av.cod_aluno,
                'observacoes': getattr(av, 'observacoes', '')
            }
            for av in avaliacoes
        ]
        request.session['ultima_avaliacao'] = (
            request.session['avaliacoes'][0] if avaliacoes else None)
    except Exception:
        messages.error(request, "Erro ao buscar avaliações.")
    return redirect('perfil', cod_aluno=cod_aluno)

def adicionar_treino(request):

    if not so_instrutor(request):
        return render(request, '403.html', status=403)

    if request.method != 'POST':
        return JsonResponse({"message": "Método não permitido."}, status=405)

    try:
        data = json.loads(request.body)

        cod_aluno = data.get('cod_aluno')
        cod_instrutor = request.session.get('cod_instrutor')
        tipo_treino = data.get('tipo_treino')
        # Sem data no formulario, o treino comeca hoje em Sao Paulo.
        # Ano absurdo (ex.: 0026, erro comum no input date) tambem cai
        # para hoje, senao o treino some do grafico e das listas.
        data_inicio_parseada = _parse_data(data.get('data_inicio'))
        if data_inicio_parseada is None or data_inicio_parseada.year < 2000:
            data_inicio_parseada = _hoje_sp()
        data_inicio = data_inicio_parseada.isoformat()
        dia_semana = data.get('dia_semana')

        if not all([cod_aluno, cod_instrutor, tipo_treino, dia_semana]):
            return JsonResponse({"message": "Todos os campos obrigatórios devem ser preenchidos."}, status=400)

        if not aluno_do_instrutor(request, int(cod_aluno)):
            return JsonResponse({"message": "Aluno não vinculado a este instrutor."}, status=403)

        treino_payload = {
            "tipo_treino": tipo_treino,
            "cod_aluno": int(cod_aluno),
            "cod_instrutor": int(cod_instrutor),
            "objetivo": data.get('objetivo', ''),
            "observacoes": data.get('observacoes', ''),
            "data_inicio": data_inicio,
            "data_final": data.get('data_final') or None,
            "dia_semana": dia_semana
        }

        def fallback_api(dados):
            # Rota antiga espera a PK gerada no cliente; so aqui o
            # sorteio continua. No ORM quem gera e a sequence.
            cod = data.get('cod_treino') or int(uuid.uuid4().int % 1000000)
            response = api.post(
                f"{BASE_URL}/criar/treino/aluno",
                json={**dados, "cod_treino": cod}, timeout=API_TIMEOUT)
            if response.status_code not in [200, 201]:
                logger.warning('API recusou criar treino: status %s',
                               response.status_code)
                raise RuntimeError(_erro_api(
                    response,
                    'Não foi possível criar o treino. Confira os dados e tente novamente.'))
            # Carimbo de criacao para o grafico da semana.
            try:
                supabase.table('treino').update(
                    {'criado_em': datetime.now(FUSO_SP).isoformat()}
                ).eq('cod_treino', cod).execute()
            except Exception:
                pass
            return cod

        cod_treino = escritas_orm.criar_treino(
            treino_payload, fallback_api)

        _notificar(request, [('aluno', int(cod_aluno)), ('admin', None)],
                   'treino_novo', 'Novo treino para você',
                   f"Seu instrutor criou o treino {tipo_treino}. Abra seu perfil para ver os exercícios.",
                   'treino', cod_treino)
        return JsonResponse({"status": "success", "cod_treino": cod_treino,
                             "cod_aluno": int(cod_aluno),
                             "tipo_treino": tipo_treino,
                             "data_inicio": data_inicio})

    except json.JSONDecodeError:
        return JsonResponse({"message": "Dados inválidos no corpo da requisição."}, status=400)
    except (RuntimeError, IntegrityError, ValueError, ValidationError) as erro:
        return JsonResponse({
            "message": "Erro ao criar treino.",
            "erro": str(erro) or 'Não foi possível criar o treino. Confira os dados e tente novamente.',
        }, status=400)
    except Exception:
        logger.exception('Erro inesperado ao criar treino')
        return JsonResponse({"message": "Erro inesperado. Tente novamente."}, status=500)


def adicionar_exercicios_ao_treino(request):

    if not so_instrutor(request):
        return render(request, '403.html', status=403)

    if request.method != 'POST':
        return JsonResponse({"message": "Método não permitido."}, status=405)

    try:
        data = json.loads(request.body)
        exercicios = data.get('exercicios', [])

        if not exercicios or not isinstance(exercicios, list):
            return JsonResponse({"message": "A lista de exercícios é obrigatória."}, status=400)

        for ex in exercicios:
            if not isinstance(ex, dict):
                return JsonResponse({"message": "Exercício inválido na lista."}, status=400)
            if not treino_do_instrutor(request, ex.get('cod_treino')):
                return JsonResponse({"message": "Treino não vinculado a este instrutor."}, status=403)

        # Valida todos antes de gravar qualquer um: lista com item
        # invalido nao pode deixar metade dos exercicios no treino.
        payloads = []
        for ex in exercicios:
            for campo in ('cod_treino', 'exercicio', 'serie',
                          'repeticao', 'intervalo'):
                if ex.get(campo) in (None, ''):
                    return JsonResponse({"message": f"O campo {campo} é obrigatório."}, status=400)
            try:
                payloads.append({
                    "cod_treino": int(ex["cod_treino"]),
                    "exercicio": str(ex["exercicio"]).strip(),
                    "serie": int(ex["serie"]),
                    "repeticao": int(ex["repeticao"]),
                    "intervalo": str(ex["intervalo"]),
                    "carga": float(ex.get("carga") or 0),
                })
            except (TypeError, ValueError):
                return JsonResponse({"message": "Confira série, repetição e carga dos exercícios."}, status=400)
            if not payloads[-1]["exercicio"]:
                return JsonResponse({"message": "O campo exercicio é obrigatório."}, status=400)

        def fallback_api(itens):
            for payload in itens:
                response = api.post(
                    f"{BASE_URL}/criar/exercicio/treino",
                    json=payload, timeout=API_TIMEOUT)
                if response.status_code not in [200, 201]:
                    logger.warning('API recusou criar exercicio: status %s',
                                   response.status_code)
                    raise RuntimeError(_erro_api(
                        response,
                        'Não foi possível criar o exercício. Confira os dados e tente novamente.'))
            return len(itens)

        escritas_orm.criar_exercicios(payloads, fallback_api)

        linha_treino = _linha('treino', 'cod_treino', exercicios[0].get('cod_treino'))
        _notificar(request, [('aluno', linha_treino.get('cod_aluno')), ('admin', None)],
                   'exercicios_novos', 'Exercícios atualizados no seu treino',
                   f"{len(exercicios)} exercício(s) foram adicionados ao seu treino.",
                   'treino', exercicios[0].get('cod_treino'))
        return JsonResponse({"status": "success", "message": "Exercícios cadastrados com sucesso."})

    except json.JSONDecodeError as e:
        logger.exception("Erro ao processar JSON de exercicios")
        return JsonResponse({"message": "Erro ao processar JSON."}, status=400)
    except (RuntimeError, IntegrityError) as erro:
        return JsonResponse({
            "message": "Erro ao criar exercício.",
            "erro": str(erro) or 'Não foi possível criar o exercício. Confira os dados e tente novamente.',
        }, status=400)
    except Exception:
        logger.exception('Erro inesperado ao criar exercicios')
        return JsonResponse({"message": "Erro inesperado. Tente novamente."}, status=500)

def _grafico_imc_png(avaliacoes):
    """PNG (bytes) da evolução do IMC, ou None sem dados suficientes."""
    pontos = []
    for a in avaliacoes or []:
        if a.get("imc") in (None, ""):
            continue
        rotulo = str(a.get("data_avaliacao") or "")
        try:
            rotulo = datetime.strptime(rotulo[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            pass
        try:
            pontos.append((rotulo, float(a["imc"])))
        except (ValueError, TypeError):
            continue
    if not pontos:
        return None
    fig = plt.figure(figsize=(6, 3))
    try:
        plt.plot([p[0] for p in pontos], [p[1] for p in pontos],
                 marker='o', linestyle='-', color='#b8860b')
        plt.title("Evolução do IMC")
        plt.xlabel("Data")
        plt.ylabel("IMC")
        plt.grid(True)
        plt.tight_layout()
        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=130)
        return buf.getvalue()
    finally:
        plt.close(fig)


def _pdf_relatorio_aluno(aluno_data, treinos, avaliacoes, grafico_png):
    """Monta o PDF do relatório em memória com ReportLab."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    def txt(valor):
        return str(valor) if valor not in (None, "") else "-"

    def esc(valor):
        # Texto de usuario dentro de Paragraph e markup do ReportLab:
        # escapar sempre, senao "A & B <i>" derruba a geracao.
        return xml_escape(txt(valor))

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle('titulo', parent=estilos['Title'], fontSize=18,
                            textColor=colors.HexColor('#111114'), spaceAfter=14)
    secao = ParagraphStyle('secao', parent=estilos['Heading2'], fontSize=13,
                           textColor=colors.HexColor('#111114'),
                           spaceBefore=16, spaceAfter=8)
    subsecao = ParagraphStyle('subsecao', parent=estilos['Heading3'], fontSize=11,
                              spaceBefore=12, spaceAfter=6)
    corpo = estilos['BodyText']

    def tabela(cabecalho, linhas):
        dados = [cabecalho] + linhas
        tab = Table(dados, repeatRows=1, hAlign='LEFT')
        tab.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#111114')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#ffd000')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1),
             [colors.white, colors.HexColor('#f5f5f5')]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]))
        return tab

    nome = txt(aluno_data.get("nome"))
    nome = nome_completo(nome, aluno_data.get("sobrenome"))
    story = [
        Paragraph("Relatório Completo do Aluno", titulo),
        Paragraph("Dados do Aluno", secao),
        Paragraph(f"<b>Nome:</b> {esc(nome)}", corpo),
        Paragraph(f"<b>Email:</b> {esc(aluno_data.get('email'))}", corpo),
        Paragraph(f"<b>Telefone:</b> {esc(aluno_data.get('telefone'))}", corpo),
        Paragraph("Avaliações Físicas", secao),
    ]
    if avaliacoes:
        story.append(tabela(
            ["Data", "Peso (kg)", "Altura (m)", "IMC", "Observações"],
            [[txt(a.get("data_avaliacao")), txt(a.get("peso")),
              txt(a.get("altura")), txt(a.get("imc")),
              txt(a.get("observacoes"))] for a in avaliacoes]))
        if grafico_png:
            story.append(Spacer(1, 10))
            story.append(Paragraph("<b>Evolução do IMC ao longo do tempo:</b>", corpo))
            story.append(Image(io.BytesIO(grafico_png), width=15 * cm, height=7.5 * cm))
    else:
        story.append(Paragraph("Sem avaliações registradas.", corpo))

    story.append(Paragraph("Treinos", secao))
    if treinos:
        for treino in treinos:
            story.append(Paragraph(
                f"{esc(treino.get('tipo_treino'))} - {esc(treino.get('data_inicio'))}",
                subsecao))
            story.append(Paragraph(
                f"<b>Objetivo:</b> {esc(treino.get('objetivo'))}<br/>"
                f"<b>Observações:</b> {esc(treino.get('observacoes'))}", corpo))
            story.append(Spacer(1, 6))
            exercicios = treino.get("exercicios") or []
            if exercicios:
                story.append(tabela(
                    ["Exercício", "Séries", "Repetições", "Intervalo"],
                    [[txt(e.get("exercicio") or e.get("nome_exercicio")),
                      txt(e.get("serie")), txt(e.get("repeticao") or e.get("repeticoes")),
                      txt(e.get("intervalo"))] for e in exercicios]))
            else:
                story.append(Paragraph("Sem exercícios cadastrados.", corpo))
    else:
        story.append(Paragraph("Sem treinos cadastrados.", corpo))

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title=f"Relatório do aluno {nome}",
                      leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                      topMargin=1.6 * cm, bottomMargin=1.6 * cm).build(story)
    return buf.getvalue()


def gerar_relatorio_pdf(request, cod_aluno):
    if not (so_admin(request) or pode_ver_aluno(request, cod_aluno)):
        return render(request, '403.html', status=403)
    if not _modulo_ativo(request, 'relatorios_pdf'):
        return render(request, '403.html', status=403)

    try:
        # Leituras pelo ORM; escopo ja conferido em pode_ver_aluno
        # (instrutor so aluno dele, aluno so ele mesmo).
        aluno_data = leituras_orm.aluno_por_id(
            cod_aluno,
            lambda: (supabase.table("aluno").select("*")
                     .eq("cod_aluno", cod_aluno)
                     .execute().data or [{}])[0] or {})
        if not aluno_data:
            return HttpResponse("Aluno não encontrado.", status=404)
        treinos = leituras_orm.treinos_do_aluno(
            cod_aluno,
            lambda: supabase.table("treino").select("*")
            .eq("cod_aluno", cod_aluno).execute().data or [])
        exercicios = leituras_orm.exercicios_dos_treinos(
            [t["cod_treino"] for t in treinos],
            lambda: [ex for treino in treinos for ex in (
                supabase.table("exercicio").select("*")
                .eq("cod_treino", treino["cod_treino"])
                .execute().data or [])])
        por_treino = {}
        for exercicio in exercicios:
            por_treino.setdefault(
                exercicio.get("cod_treino"), []).append(exercicio)
        for treino in treinos:
            treino["exercicios"] = por_treino.get(treino["cod_treino"], [])
        avaliacoes = leituras_orm.avaliacoes_do_aluno(
            cod_aluno,
            lambda: supabase.table("avaliacao_fisica").select("*")
            .eq("cod_aluno", cod_aluno).execute().data or [])

        pdf_bytes = _pdf_relatorio_aluno(
            aluno_data, treinos, avaliacoes, _grafico_imc_png(avaliacoes))
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'inline; filename="relatorio_aluno_{cod_aluno}.pdf"'
        return response
    except Exception:
        logger.exception("Erro ao gerar relatório PDF do aluno %s", cod_aluno)
        return HttpResponse(
            "Não foi possível gerar o relatório agora. Tente novamente em instantes.",
            status=500)


def _pdf_relatorio_instrutor(instrutor_data, alunos, total_treinos, total_avaliacoes):
    """PDF do instrutor: dados, carga e alunos vinculados."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer,
                                    Table, TableStyle)

    def txt(valor):
        return str(valor) if valor not in (None, "") else "-"

    def esc(valor):
        # Texto de usuario dentro de Paragraph e markup do ReportLab:
        # escapar sempre, senao "A & B <i>" derruba a geracao.
        return xml_escape(txt(valor))

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle('titulo_i', parent=estilos['Title'], fontSize=18,
                            textColor=colors.HexColor('#111114'), spaceAfter=14)
    secao = ParagraphStyle('secao_i', parent=estilos['Heading2'], fontSize=13,
                           textColor=colors.HexColor('#111114'),
                           spaceBefore=16, spaceAfter=8)
    corpo = estilos['BodyText']
    ativos = sum(1 for a in alunos if status_bool(a.get('status')) is True)
    story = [
        Paragraph("Relatório do Instrutor", titulo),
        Paragraph("Dados do Instrutor", secao),
        Paragraph(f"<b>Nome:</b> {esc(instrutor_data.get('nome'))}", corpo),
        Paragraph(f"<b>Email:</b> {esc(instrutor_data.get('email'))}", corpo),
        Paragraph(f"<b>Telefone:</b> {esc(instrutor_data.get('telefone'))}", corpo),
        Paragraph(f"<b>Num. Confef:</b> {esc(instrutor_data.get('num_confef'))}", corpo),
        Paragraph(f"<b>Função:</b> {esc(instrutor_data.get('funcao'))}", corpo),
        Paragraph("Carga e desempenho", secao),
        Paragraph(f"<b>Alunos vinculados:</b> {len(alunos)} ({ativos} ativo(s))", corpo),
        Paragraph(f"<b>Treinos criados:</b> {total_treinos}", corpo),
        Paragraph(f"<b>Avaliações realizadas:</b> {total_avaliacoes}", corpo),
        Paragraph("Alunos vinculados", secao),
    ]
    if alunos:
        dados = [["Aluno", "Email", "Telefone", "Status"]] + [
            [txt(nome_completo(a.get('nome'), a.get('sobrenome'))),
             txt(a.get('email')), txt(a.get('telefone')),
             status_texto(a.get('status'))] for a in alunos]
        tab = Table(dados, repeatRows=1, hAlign='LEFT')
        tab.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#111114')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#ffd000')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1),
             [colors.white, colors.HexColor('#f5f5f5')]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(tab)
    else:
        story.append(Paragraph("Nenhum aluno vinculado.", corpo))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4,
                      title=f"Relatório do instrutor {txt(instrutor_data.get('nome'))}",
                      leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                      topMargin=1.6 * cm, bottomMargin=1.6 * cm).build(story)
    return buf.getvalue()


def gerar_relatorio_pdf_instrutor(request, cod_instrutor):
    """Admin gera o PDF do instrutor a partir da área dele."""
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if not _modulo_ativo(request, 'relatorios_pdf'):
        return render(request, '403.html', status=403)
    try:
        instrutor_data = _linha('instrutor', 'cod_instrutor', cod_instrutor)
        if not instrutor_data:
            return HttpResponse("Instrutor não encontrado.", status=404)
        alunos = leituras_orm.alunos_do_instrutor(
            cod_instrutor,
            lambda: supabase.table("aluno").select("*").eq(
                "Cod_instrutor", cod_instrutor).execute().data or [])
        total_treinos = leituras_orm.contagem_treinos_instrutor(
            cod_instrutor,
            lambda: len(supabase.table("treino").select("cod_treino, academia_id").eq(
                "cod_instrutor", cod_instrutor).execute().data or []))
        total_avaliacoes = leituras_orm.contagem_avaliacoes_instrutor(
            cod_instrutor,
            lambda: len(supabase.table("avaliacao_fisica").select("id, academia_id").eq(
                "cod_instrutor", cod_instrutor).execute().data or []))
        pdf_bytes = _pdf_relatorio_instrutor(
            instrutor_data, alunos, total_treinos, total_avaliacoes)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = (
            f'inline; filename="relatorio_instrutor_{cod_instrutor}.pdf"')
        return response
    except Exception:
        logger.exception("Erro ao gerar relatório PDF do instrutor %s", cod_instrutor)
        return HttpResponse(
            "Não foi possível gerar o relatório agora. Tente novamente em instantes.",
            status=500)

###########

def register_view(request):
    """Cadastro publico fechado (B02): acesso somente por convite.

    A rota continua existindo so para explicar o caminho certo.
    Nenhuma conta nasce aqui -- nem ativa, nem orfa aproveitavel --
    porque e-mail digitado sem verificacao permitia registrar o
    e-mail de outra pessoa e depois entrar como ela.
    """
    return render(request, "accounts/register.html", status=410)


def _ator_usuario(request):
    """auth_user do admin da sessao, ou None (auditoria/criado_por)."""
    user_id = request.session.get('user_id')
    if not user_id:
        return None
    try:
        return (get_user_model().objects.using(convites.alias())
                .filter(pk=user_id).first())
    except (DatabaseError, ValueError, TypeError):
        return None


def _auditar_primeiro_acesso(request, acao, papel, codigo, detalhes):
    from .models_plataforma import AuditoriaPlataforma

    try:
        AuditoriaPlataforma.registrar(
            acao, academia_id=request.session.get('academia_id'),
            ator=_ator_usuario(request),
            entidade=papel, entidade_id=codigo, detalhes=detalhes,
            ator_rotulo=limpar_none(request.session.get('username')))
    except Exception:
        logger.exception('Falha ao auditar %s de %s %s',
                         acao, papel, codigo)


def _revogar_convite_primeiro_acesso(request, papel, codigo):
    try:
        revogados = convites.revogar_primeiro_acesso(papel, codigo)
    except Exception:
        logger.exception('Falha ao revogar convite de %s %s',
                         papel, codigo)
        return 0
    if revogados:
        _auditar_primeiro_acesso(
            request, 'convite_primeiro_acesso_revogado', papel, codigo,
            {'papel': papel})
    return revogados


def _revogar_convite_se_mudou(request, papel, codigo, antes, dados):
    """Troca de e-mail ou inativacao invalida convite pendente."""
    email_antes = limpar_none((antes or {}).get('email')).lower()
    email_novo = limpar_none((dados or {}).get('email')).lower()
    inativou = (dados or {}).get('status') is False
    if (email_novo and email_novo != email_antes) or inativou:
        _revogar_convite_primeiro_acesso(request, papel, codigo)


def enviar_convite_primeiro_acesso(request, papel, codigo):
    """Admin emite/reenvia convite de aluno/instrutor (modal).

    Sem impersonacao: a acao vive na area do admin. O registro
    precisa estar ativo, com e-mail valido e ainda sem login;
    conta existente com o mesmo e-mail nunca e vinculada aqui.
    Sucesso fecha o modal; erro reabre com o e-mail digitado.
    """
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if papel not in convites.PAPEIS_PRIMEIRO_ACESSO:
        return HttpResponse(status=404)
    if request.method != 'POST':
        return redirect('dashboard')
    coluna = 'cod_aluno' if papel == 'aluno' else 'cod_instrutor'
    rotulo = 'Aluno' if papel == 'aluno' else 'Instrutor'
    registro = _linha(papel, coluna, codigo)
    email_digitado = (request.POST.get('email') or '').strip().lower()
    email = email_digitado or limpar_none(registro.get('email')).lower()
    nome = nome_completo(registro.get('nome'),
                         registro.get('sobrenome'))

    def erro(mensagem):
        request.session['convite_primeiro_acesso_erro'] = {
            'papel': papel, 'codigo': codigo, 'nome': nome,
            'email': email, 'mensagem': mensagem,
        }
        return redirect('dashboard')

    if not registro:
        return erro(f'{rotulo} não encontrado para convidar.')
    if status_bool(registro.get('status')) is False:
        return erro(f'{rotulo} inativo não recebe convite. '
                    'Reative o cadastro antes.')
    if registro.get('ID_auth'):
        return erro(f'{rotulo} já tem login vinculado. '
                    'Não é preciso convite de primeiro acesso.')
    try:
        validate_email(email)
    except ValidationError:
        return erro('Informe um e-mail válido para enviar o convite.')
    if not convites.primeiro_acesso_disponivel():
        return erro(
            'Convite de aluno/instrutor aguardando a migration 0005 '
            'ser aplicada. Nada foi enviado.')
    # E-mail corrigido no modal grava no cadastro antes de emitir:
    # o aceite confere o e-mail vigente do registro.
    if email != limpar_none(registro.get('email')).lower():
        try:
            if papel == 'aluno':
                escritas_orm.atualizar_aluno(
                    codigo, {'email': email},
                    lambda dados: supabase.table('aluno')
                    .update(dados).eq('cod_aluno', codigo).execute())
            else:
                escritas_orm.atualizar_instrutor(
                    codigo, {'email': email},
                    lambda dados: supabase.table('instrutor')
                    .update(dados).eq('cod_instrutor', codigo)
                    .execute())
        except Exception:
            logger.exception('Erro ao corrigir e-mail de %s %s',
                             papel, codigo)
            return erro('Não foi possível salvar o e-mail agora. '
                        'Confira e tente de novo.')
    try:
        with transaction.atomic(using=convites.alias()):
            convite, token, era_reenvio = \
                convites.emitir_primeiro_acesso(
                    papel, codigo, nome, email,
                    criado_por=_ator_usuario(request))
            _auditar_primeiro_acesso(
                request,
                'convite_primeiro_acesso_reemitido' if era_reenvio
                else 'convite_primeiro_acesso_criado',
                papel, codigo, {'email': email, 'papel': papel})
    except Exception:
        logger.exception('Erro ao emitir convite de %s %s',
                         papel, codigo)
        return erro('Não foi possível emitir o convite agora. '
                    'Tente de novo em alguns minutos.')
    enviado, motivo = convites.tentar_enviar_primeiro_acesso(
        request, convite, token)
    if enviado:
        _auditar_primeiro_acesso(
            request, 'convite_primeiro_acesso_enviado', papel, codigo,
            {'email': email, 'papel': papel})
        messages.success(
            request,
            f'Convite de primeiro acesso enviado para {email}. '
            'O link vale por 7 dias e é de uso único.')
    else:
        _auditar_primeiro_acesso(
            request, 'convite_primeiro_acesso_envio_falhou', papel,
            codigo, {'email': email, 'papel': papel, 'motivo': motivo})
        rotulo_motivo = convites.MOTIVOS_ROTULOS.get(
            motivo, 'envio pendente')
        messages.warning(
            request,
            f'Convite criado para {email}, mas {rotulo_motivo}. '
            'Reenvie quando estiver configurado; o link anterior '
            'deixa de valer a cada reenvio.')
    return redirect('dashboard')

def listar_instrutores(request):
    # A lista de instrutores vive na aba Instrutores da dashboard do admin.
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return redirect('dashboard')


# --- Pix manual idempotente (B06) ----------------------------------
# Regra: aluno so cancela o proprio Pix ainda pendente; aprovado nao
# cancela nem regride. A mensalidade da competencia tem referencia
# deterministica (aluno/pix.py): clique duplo devolve o pendente
# existente, intencao registrada antes do provedor e a trava, e
# pendente antigo so sai com cancelamento confirmado (fail-closed).
STATUS_PIX_PENDENTE = pix_mod.STATUS_PENDENTES
STATUS_PIX_CANCELADO = pix_mod.STATUS_CANCELADO


def _atualizar_status_supabase(mp_payment_id, dados):
    """Fallback Supabase com a mesma condicao de estado do ORM."""
    dados = dict(dados)
    atuais = dados.pop('_status_atuais', [])
    query = supabase.table('pagamentos').update(dados).eq(
        'mp_payment_id', str(mp_payment_id))
    if atuais:
        query = query.in_('status', atuais)
    return query.execute()


def _cancelar_pix_no_mercado_pago(mp_payment_id):
    """Cancela no Mercado Pago. Retorna (ok, status_final)."""
    if not mp_payment_id or str(mp_payment_id).startswith('intencao:'):
        return True, 'cancelled'
    try:
        resp = sdk.payment().update(str(mp_payment_id), {"status": "cancelled"})
    except Exception:
        logger.exception('Falha ao cancelar Pix %s no Mercado Pago', mp_payment_id)
        return False, None
    corpo = (resp or {}).get('response') or {}
    status = pix_mod.normalizar_status(corpo.get('status'))
    if status in STATUS_PIX_CANCELADO:
        return True, 'cancelled'
    # Recusa pode ser porque ja foi pago/cancelado: confere o estado
    # real antes de decidir, para nao divergir do Mercado Pago.
    try:
        atual = (sdk.payment().get(str(mp_payment_id)) or {}).get('response') or {}
    except Exception:
        atual = {}
    status_atual = pix_mod.normalizar_status(atual.get('status'))
    if status_atual in STATUS_PIX_CANCELADO:
        return True, 'cancelled'
    if status_atual:
        return False, status_atual
    logger.warning('Mercado Pago nao cancelou o Pix %s: %s', mp_payment_id,
                   json.dumps(resumir_erro_mp(resp), ensure_ascii=False))
    return False, status or None


def _cancelar_pix_local(pagamento):
    """Cancela MP + registro local. Retorna (ok, status_final)."""
    ok, status_final = _cancelar_pix_no_mercado_pago(
        pagamento.get('mp_payment_id'))
    if not ok:
        # Sincroniza o estado real (ex.: aprovado) sem fingir
        # cancelado; a maquina de estados impede regressao.
        if status_final:
            try:
                escritas_orm.atualizar_status_pagamento(
                    pagamento.get('mp_payment_id'), status_final,
                    lambda dados: _atualizar_status_supabase(
                        pagamento.get('mp_payment_id'), dados))
            except Exception:
                logger.exception(
                    'Falha ao sincronizar status do Pix %s',
                    pagamento.get('mp_payment_id'))
        return False, status_final
    try:
        escritas_orm.atualizar_status_pagamento(
            pagamento.get('mp_payment_id'), "cancelled",
            lambda dados: _atualizar_status_supabase(
                pagamento.get('mp_payment_id'), dados))
    except Exception:
        logger.exception(
            'Pix cancelado no MP mas nao no registro local %s',
            pagamento.get('mp_payment_id'))
        return False, 'cancelled'
    return True, 'cancelled'


def _pagamentos_do_aluno(cod_aluno):
    return leituras_orm.pagamentos_do_aluno(
        cod_aluno,
        lambda: supabase.table('pagamentos').select('*')
        .eq('aluno', cod_aluno).execute().data or [])


def _cancelar_pix_pendentes(pagamentos):
    """Cancela pendentes antigos, fail-closed (B06).

    Retorna (ok, motivo): leitura/cancelamento sem confirmacao
    nao libera gerar outro QR pagavel; aprovado no provedor
    significa mensalidade paga.
    """
    for pagamento in pagamentos:
        if not pix_mod.eh_pendente(pagamento.get('status')):
            continue
        if not pagamento.get('mp_payment_id'):
            return False, 'erro'
        ok, status_final = _cancelar_pix_local(pagamento)
        if not ok and pix_mod.eh_aprovado(status_final):
            return False, 'aprovado'
        if not ok:
            return False, 'erro'
    return True, None


def cancelar_pagamento_pix(request, cod_aluno, mp_payment_id):
    if not pode_agir_como_aluno(request, cod_aluno):
        return JsonResponse({'error': 'Não autorizado.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Método não permitido.'}, status=405)
    try:
        pagamento = leituras_orm.pagamento_por_mp_payment_id(
            mp_payment_id,
            lambda: (supabase.table('pagamentos').select('*')
                     .eq('mp_payment_id', str(mp_payment_id)).limit(1)
                     .execute().data or [{}])[0] or {}) or None
    except Exception:
        pagamento = None
    if not pagamento or pagamento.get('aluno') != cod_aluno:
        return JsonResponse({'error': 'Pix não encontrado.'}, status=404)
    status_atual = pix_mod.normalizar_status(pagamento.get('status'))
    if status_atual in STATUS_PIX_CANCELADO:
        return JsonResponse({'status': 'cancelled', 'mensagem': 'Este Pix já estava cancelado.'})
    if status_atual not in STATUS_PIX_PENDENTE:
        return JsonResponse({'error': 'Só é possível cancelar um Pix pendente. Pagamento aprovado não é cancelado.'}, status=400)
    ok, status_final = _cancelar_pix_local(pagamento)
    if not ok:
        if pix_mod.eh_aprovado(status_final):
            return JsonResponse({'error': 'Este Pix já foi aprovado e não pode ser cancelado.', 'status': status_final}, status=400)
        return JsonResponse({'error': 'Não foi possível cancelar o Pix agora. Tente de novo em alguns minutos.'}, status=502)
    linha_aluno = _linha('aluno', 'cod_aluno', cod_aluno)
    nome_aluno = nome_completo(linha_aluno.get('nome'), linha_aluno.get('sobrenome')) or 'Aluno'
    _notificar(request, [('admin', None)],
               'pagamento_pix_cancelado', 'Pix de mensalidade cancelado',
               f"{nome_aluno} cancelou o Pix pendente de R$ {formatar_brl(pagamento.get('valor'))}.",
               'pagamento', None)
    return JsonResponse({'status': 'cancelled', 'mensagem': 'Pix cancelado. Você pode gerar um novo quando quiser.'})


def _resposta_pix(request, quer_json, cod_aluno, valor, status,
                  mp_payment_id, qr_code, qr_code_base64):
    if quer_json:
        return JsonResponse({
            'qr_code': qr_code,
            'qr_code_base64': qr_code_base64,
            'status': status,
            'valor': valor,
            'valor_fmt': formatar_brl(valor),
            'mp_payment_id': mp_payment_id,
        })
    return render(request, 'pagamento_qrcode.html', {
        'qr_code': qr_code,
        'qr_code_base64': qr_code_base64,
        'status': status,
        'valor': valor,
        'valor_fmt': formatar_brl(valor),
        'cod_aluno': cod_aluno,
        'mp_payment_id': mp_payment_id,
    })


def _erro_pix(request, quer_json, cod_aluno, mensagem, status=400):
    if quer_json:
        return JsonResponse({'error': mensagem}, status=status)
    messages.error(request, mensagem)
    return redirect('perfil', cod_aluno=cod_aluno)


def criar_pagamento_pix(request, cod_aluno):

    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    quer_json = request.headers.get('X-Requested-With') == 'fetch'

    if request.method != 'POST':
        return redirect('perfil', cod_aluno=cod_aluno)

    if not _modulo_ativo(request, 'pix_manual'):
        return _erro_pix(
            request, quer_json, cod_aluno,
            'Pagamento por Pix está desativado nesta academia. '
            'Fale com a administração para pagar a mensalidade.',
            status=403)
    nome = request.POST.get('nome')
    email = request.POST.get('email')
    documento_tipo = request.POST.get('identificationType')
    documento_numero = request.POST.get('identificationNumber')
    # Mesma fonte do card Faturamento: plano vigente do aluno
    # (aluno.Cod_plano -> planos.valor_mensal), lido do banco agora.
    # Nunca pagamento anterior, valor do POST ou cache.
    plano = plano_atual_do_aluno(cod_aluno)
    if not plano.get('Cod_plano'):
        return _erro_pix(request, quer_json, cod_aluno,
                         'Aluno sem plano definido. Fale com a academia.')
    try:
        valor = round(float(plano.get('valor_mensalidade')), 2)
    except (TypeError, ValueError):
        valor = 0
    if valor <= 0:
        return _erro_pix(request, quer_json, cod_aluno,
                         'Valor do plano não definido. Fale com a academia.')

    # Payload minimo valido do Pix (POST /v1/payments): normaliza
    # pagador e falha com mensagem clara sem chamar o provedor.
    linha_aluno_pix = _linha('aluno', 'cod_aluno', cod_aluno)
    email = (email or linha_aluno_pix.get('email') or '').strip().lower()
    nome = (nome or nome_completo(linha_aluno_pix.get('nome'),
                                  linha_aluno_pix.get('sobrenome'))
            or '').strip()
    documento = re.sub(r'\D', '', documento_numero or '')
    if len(documento) == 11:
        documento_tipo = 'CPF'
    elif len(documento) == 14:
        documento_tipo = 'CNPJ'
    erro_dados = None
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        erro_dados = 'Confira o e-mail para gerar o Pix.'
    elif len(documento) not in (11, 14):
        erro_dados = 'Confira o CPF/CNPJ para gerar o Pix (só números, 11 ou 14 dígitos).'
    elif len(documento) == 11 and not cpf_valido(documento):
        erro_dados = 'Confira o CPF para gerar o Pix (dígitos verificadores inválidos).'
    elif not nome:
        erro_dados = 'Confira o nome para gerar o Pix.'
    if erro_dados:
        return _erro_pix(request, quer_json, cod_aluno, erro_dados)

    # B06: estado atual da mensalidade decide antes do provedor.
    # Leitura sem confirmacao nao gera QR novo (fail-closed).
    academia_id = tenant.academia_id() if tenant.ativo() else \
        linha_aluno_pix.get('academia_id')
    competencia = pix_mod.competencia_atual()
    try:
        todos = _pagamentos_do_aluno(cod_aluno)
    except Exception:
        logger.exception(
            'Falha ao ler pagamentos do aluno %s', cod_aluno)
        return _erro_pix(
            request, quer_json, cod_aluno,
            'Não foi possível conferir o Pix atual. '
            'Tente de novo em alguns minutos.', status=502)

    def _da_competencia(pagamento):
        return (pix_mod.mesma_competencia(pagamento, competencia)
                and pix_mod.centavos(pagamento.get('valor'))
                == pix_mod.centavos(valor))

    if any(pix_mod.eh_aprovado(pg.get('status'))
           and _da_competencia(pg) for pg in todos):
        return _erro_pix(
            request, quer_json, cod_aluno,
            'Sua mensalidade já consta como paga. '
            'Se precisar de ajuda, fale com a academia.')

    # Clique duplo/retry: pendente valido da mesma mensalidade e
    # devolvido como esta, sem chamar o provedor nem notificar.
    pendente_atual = next(
        (pg for pg in todos
         if pix_mod.eh_pendente(pg.get('status'))
         and _da_competencia(pg) and pg.get('qr_code')
         and pg.get('mp_payment_id')), None)
    if pendente_atual:
        return _resposta_pix(
            request, quer_json, cod_aluno, valor,
            pendente_atual.get('status') or 'pending',
            str(pendente_atual['mp_payment_id']),
            pendente_atual['qr_code'],
            pendente_atual.get('qr_code_base64') or '')

    # Pendentes de outra competencia/valor so saem com
    # cancelamento confirmado no provedor.
    ok_cancelamento, motivo = _cancelar_pix_pendentes(todos)
    if not ok_cancelamento:
        mensagem = (
            'Sua mensalidade já consta como paga. '
            'Se precisar de ajuda, fale com a academia.'
            if motivo == 'aprovado' else
            'Não foi possível cancelar o Pix pendente anterior. '
            'Tente de novo em alguns minutos.')
        return _erro_pix(request, quer_json, cod_aluno, mensagem)

    geracao = sum(
        1 for pg in todos
        if _da_competencia(pg)
        and pix_mod.normalizar_status(pg.get('status')) in (
            pix_mod.STATUS_CANCELADO + pix_mod.STATUS_EXPIRADO
            + pix_mod.STATUS_RECUSADO))
    referencia = pix_mod.referencia(
        academia_id, cod_aluno, competencia,
        plano.get('Cod_plano'), valor, geracao=geracao)
    registro_intencao = {
        'aluno': cod_aluno,
        'email': email,
        'valor': valor,
        'status': pix_mod.STATUS_INTENCAO,
        'mp_payment_id': pix_mod.mp_id_intencao(referencia),
        'qr_code': None,
        'qr_code_base64': None,
    }

    def _intencao_supabase(registro):
        try:
            resposta = supabase.table('pagamentos').insert(
                registro).execute()
            linhas = resposta.data or []
            return (linhas[0] if linhas else registro), True
        except Exception:
            existente = (supabase.table('pagamentos').select('*')
                         .eq('mp_payment_id',
                             registro['mp_payment_id'])
                         .limit(1).execute().data or [])
            if existente:
                return existente[0], False
            raise

    try:
        intencao, criada = escritas_orm.registrar_intencao_pix(
            registro_intencao, _intencao_supabase)
    except Exception:
        logger.exception(
            'Falha ao registrar intencao Pix do aluno %s', cod_aluno)
        return _erro_pix(
            request, quer_json, cod_aluno,
            'Não foi possível gerar o Pix agora. '
            'Tente de novo em alguns minutos.', status=502)
    if not criada:
        # Outra requisicao da mesma mensalidade esta gerando (ou
        # ja gerou): nunca um segundo QR.
        if pix_mod.eh_pendente(intencao.get('status')) \
                and intencao.get('qr_code'):
            return _resposta_pix(
                request, quer_json, cod_aluno, valor,
                intencao.get('status') or 'pending',
                str(intencao.get('mp_payment_id')),
                intencao['qr_code'],
                intencao.get('qr_code_base64') or '')
        return _erro_pix(
            request, quer_json, cod_aluno,
            'A geração do Pix já está em andamento. '
            'Aguarde alguns segundos e tente de novo.', status=409)

    partes_nome = nome.split()
    payer = {
        "email": email,
        "first_name": partes_nome[0],
        "identification": {"type": documento_tipo, "number": documento},
    }
    if len(partes_nome) > 1:
        payer["last_name"] = ' '.join(partes_nome[1:])
    pagamento_data = {
        "transaction_amount": valor,
        "description": "Mensalidade Academia",
        "payment_method_id": "pix",
        "external_reference": referencia,
        "payer": payer,
    }
    url_notificacao = getattr(
        settings, 'MERCADO_PAGO_NOTIFICATION_URL', '') or ''
    if url_notificacao.startswith('https://'):
        pagamento_data["notification_url"] = url_notificacao

    try:
        try:
            from mercadopago.config import RequestOptions
            opcoes = RequestOptions()
            opcoes.custom_headers = {
                'x-idempotency-key':
                    pix_mod.chave_idempotencia(referencia)}
            pagamento_response = sdk.payment().create(
                pagamento_data, opcoes)
        except ImportError:
            pagamento_response = sdk.payment().create(pagamento_data)
    except Exception:
        logger.exception(
            'Falha ao chamar o Mercado Pago para o aluno %s', cod_aluno)
        pagamento_response = {}
    pagamento = (pagamento_response or {}).get("response") or {}
    transacao = ((pagamento.get("point_of_interaction") or {})
                 .get("transaction_data") or {})

    if pagamento.get('id') and transacao.get('qr_code'):
        qr_code = transacao["qr_code"]
        qr_code_base64 = transacao.get("qr_code_base64") or ''
        status = pix_mod.normalizar_status(
            pagamento.get("status") or 'pending')
        mp_payment_id = str(pagamento["id"])
        registro = {
            "aluno": cod_aluno,
            "email": email,
            "valor": valor,
            "status": status,
            "mp_payment_id": mp_payment_id,
            "qr_code": qr_code,
            "qr_code_base64": qr_code_base64,
        }

        def _concluir_supabase(registro_final):
            return (supabase.table('pagamentos')
                    .update({
                        'mp_payment_id': registro_final['mp_payment_id'],
                        'status': registro_final['status'],
                        'qr_code': registro_final['qr_code'],
                        'qr_code_base64':
                            registro_final['qr_code_base64'],
                    })
                    .eq('mp_payment_id',
                        pix_mod.mp_id_intencao(referencia))
                    .eq('status', pix_mod.STATUS_INTENCAO)
                    .execute())

        concluiu = False
        try:
            concluiu = escritas_orm.concluir_intencao_pix(
                referencia, registro, _concluir_supabase)
        except Exception:
            # QR valido com conclusao local falha fica reconciliavel
            # pela referencia deterministica no webhook; nao mostrar
            # erro junto de QR valido nem gerar outro.
            logger.exception(
                'Pix gerado mas intencao nao concluida '
                '(aluno %s, mp %s)', cod_aluno,
                pix_mod.mascarar_id(mp_payment_id))
        if concluiu:
            linha_aluno = _linha('aluno', 'cod_aluno', cod_aluno)
            nome_aluno = nome_completo(
                linha_aluno.get('nome'),
                linha_aluno.get('sobrenome')) or 'Aluno'
            _notificar(
                request, [('admin', None)],
                'pagamento_pix', 'Pix de mensalidade gerado',
                f"{nome_aluno} gerou um Pix de "
                f"R$ {formatar_brl(valor)} (status {status}).",
                'pagamento', None)
        return _resposta_pix(
            request, quer_json, cod_aluno, valor, status,
            mp_payment_id, qr_code, qr_code_base64)

    # Provedor recusou: libera a intencao para nova tentativa.
    try:
        escritas_orm.liberar_intencao_pix(
            referencia,
            lambda mp_intencao: supabase.table('pagamentos').delete()
            .eq('mp_payment_id', mp_intencao)
            .eq('status', pix_mod.STATUS_INTENCAO).execute())
    except Exception:
        logger.exception(
            'Falha ao liberar intencao Pix do aluno %s', cod_aluno)
    resumo_erro = resumir_erro_mp(pagamento_response)
    causa = ' '.join(
        str(c.get('description') or c.get('code') or '')
        for c in resumo_erro['causes'])
    logger.warning(
        'Mercado Pago nao criou o Pix do aluno %s: %s credencial=%s '
        'valor=%s documento=%s/%s digitos notification_url=%s',
        cod_aluno, json.dumps(resumo_erro, ensure_ascii=False),
        tipo_credencial(settings.MERCADO_PAGO_ACCESS_TOKEN), valor,
        documento_tipo, len(documento),
        'sim' if 'notification_url' in pagamento_data else 'nao')
    detalhe = (causa or str(pagamento.get('message') or '')).lower()
    if 'not_found' in detalhe:
        mensagem = ('O Mercado Pago não conseguiu gerar o Pix. '
                    'Confira se a conta recebedora tem chave Pix '
                    'cadastrada e tente de novo em alguns minutos.')
    elif 'payer' in detalhe or 'email' in detalhe \
            or 'identification' in detalhe:
        mensagem = 'Confira nome, e-mail e CPF/CNPJ e tente gerar o Pix de novo.'
    else:
        mensagem = 'Não foi possível gerar o Pix agora. Tente de novo em alguns minutos.'
    return _erro_pix(request, quer_json, cod_aluno, mensagem)


def _auditar_divergencia_pix(academia_id, payment_id, motivo):
    """Pendencia de reconciliacao sem dado pessoal (B06)."""
    logger.warning(
        'Webhook Pix divergente (mp %s): %s',
        pix_mod.mascarar_id(payment_id), motivo)
    try:
        from .models_plataforma import AuditoriaPlataforma

        AuditoriaPlataforma.registrar(
            'pix_webhook_divergente', academia_id=academia_id,
            entidade='pagamento',
            entidade_id=pix_mod.mascarar_id(payment_id),
            detalhes={'motivo': motivo},
            ator_rotulo='Mercado Pago')
    except Exception:
        logger.exception('Falha ao auditar divergencia Pix')


@csrf_exempt
def webhook_mercadopago(request):
    if request.method != 'POST':
        return JsonResponse({"message": "Only POST allowed"}, status=400)
    try:
        data = json.loads(request.body)
        payment_id = data.get('data', {}).get('id')
        if not payment_id:
            return JsonResponse(
                {"error": "ID do pagamento ausente"}, status=400)
        payment_id = str(payment_id)
        if not assinatura_webhook_valida(request, payment_id):
            return JsonResponse(
                {"error": "Assinatura inválida"}, status=401)
        # Nunca aprovar pelo payload: estado e valor vem da
        # consulta verificada ao provedor.
        resposta = (sdk.payment().get(payment_id) or {}).get(
            'response') or {}
        status = pix_mod.normalizar_status(resposta.get('status'))
        if not status:
            return JsonResponse(
                {"error": "Status não encontrado"}, status=400)
        pag = leituras_orm.pagamento_por_mp_payment_id(
            payment_id,
            lambda: (supabase.table('pagamentos').select('*')
                     .eq('mp_payment_id', payment_id).limit(1)
                     .execute().data or [{}])[0] or {})

        if not pag:
            # Orfao: QR nasceu no provedor e o registro local
            # falhou. Reconcilia pela referencia deterministica,
            # conferindo aluno/tenant/valor verificados.
            referencia = pix_mod.interpretar_referencia(
                resposta.get('external_reference'))
            if referencia is None:
                # Sem referencia nossa, so reconcilia se ja
                # existir linha local com esse id (transicao
                # condicional); orfao desconhecido nao aprova.
                mudou = escritas_orm.atualizar_status_pagamento(
                    payment_id, status,
                    lambda dados: _atualizar_status_supabase(
                        payment_id, dados))
                if mudou:
                    return JsonResponse({"status": "updated"})
                _auditar_divergencia_pix(
                    None, payment_id, 'referencia_desconhecida')
                return JsonResponse({"status": "ignored"})
            academia_id = referencia['academia_id']
            valor_provedor = resposta.get('transaction_amount')
            if pix_mod.centavos(valor_provedor) != pix_mod.centavos(
                    referencia['valor']):
                _auditar_divergencia_pix(
                    academia_id, payment_id, 'valor_divergente')
                return JsonResponse({"status": "divergent"})
            with tenant.escopo(academia_id):
                linha_aluno = _linha(
                    'aluno', 'cod_aluno', referencia['cod_aluno'])
                if not linha_aluno:
                    _auditar_divergencia_pix(
                        academia_id, payment_id, 'aluno_fora_do_tenant')
                    return JsonResponse({"status": "divergent"})
                transacao = (
                    (resposta.get('point_of_interaction') or {})
                    .get('transaction_data') or {})
                registro = {
                    'aluno': referencia['cod_aluno'],
                    'email': ((resposta.get('payer') or {})
                              .get('email')
                              or linha_aluno.get('email') or ''),
                    'valor': float(referencia['valor']),
                    'status': 'pending',
                    'mp_payment_id': payment_id,
                    'qr_code': transacao.get('qr_code'),
                    'qr_code_base64':
                        transacao.get('qr_code_base64') or '',
                }
                # Conclui a intencao se ela existir; senao registra
                # idempotente pelo mp_payment_id unico.
                concluiu = False
                try:
                    concluiu = escritas_orm.concluir_intencao_pix(
                        resposta.get('external_reference'), registro,
                        lambda registro_final: (
                            supabase.table('pagamentos').update({
                                'mp_payment_id': payment_id,
                                'status': 'pending',
                                'qr_code': registro['qr_code'],
                                'qr_code_base64':
                                    registro['qr_code_base64'],
                            })
                            .eq('mp_payment_id', pix_mod.mp_id_intencao(
                                resposta.get('external_reference')))
                            .eq('status', pix_mod.STATUS_INTENCAO)
                            .execute()))
                except Exception:
                    logger.exception(
                        'Falha ao concluir intencao no webhook')
                if not concluiu:
                    escritas_orm.registrar_pagamento(
                        registro,
                        lambda registro_supabase: supabase
                        .table('pagamentos').insert(registro_supabase)
                        .execute())
                pag = {'aluno': referencia['cod_aluno'],
                       'academia_id': academia_id, 'status': 'pending'}

        with tenant.escopo(pag.get('academia_id')):
            mudou = escritas_orm.atualizar_status_pagamento(
                payment_id, status,
                lambda dados: _atualizar_status_supabase(
                    payment_id, dados))
            if mudou:
                linha_aluno = _linha(
                    'aluno', 'cod_aluno', pag.get('aluno'))
                nome_aluno = nome_completo(
                    linha_aluno.get('nome'),
                    linha_aluno.get('sobrenome')) or 'Aluno'
                aprovado = pix_mod.eh_aprovado(status)
                _notificar(
                    request, [('admin', None)],
                    'pagamento_aprovado' if aprovado
                    else 'pagamento_status',
                    'Pagamento aprovado' if aprovado
                    else 'Status do pagamento atualizado',
                    f"Mensalidade de {nome_aluno}: status {status}.",
                    'pagamento', None,
                    ator=('sistema', None, 'Mercado Pago'))
        return JsonResponse({"status": "updated"})
    except Exception:
        logger.exception("Erro inesperado no webhook do Mercado Pago")
        return JsonResponse(
            {"error": "Erro interno ao processar o webhook."},
            status=500)

def listar_pagamentos(request, cod_aluno):
    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)

    pagamentos = leituras_orm.pagamentos_do_aluno(
        cod_aluno,
        lambda: supabase.table('pagamentos').select("*")
        .eq("aluno", cod_aluno).execute().data or [])

    # Converter strings de criado_em para datetime
    for pag in pagamentos:
        if 'criado_em' in pag and pag['criado_em']:
            pag['criado_em'] = parser.parse(pag['criado_em'])

    aluno = leituras_orm.aluno_por_id(
        cod_aluno,
        lambda: supabase.table('aluno').select("*")
        .eq('cod_aluno', cod_aluno).single().execute().data or {})

    return render(request, 'dashboard_pagamentos.html', {
        'pagamentos': pagamentos,
        'aluno': aluno,
        'cod_aluno': cod_aluno
    })
    
def atualizar_status_pagamento(request, payment_id):

    if not so_admin(request):
        return render(request, '403.html', status=403)

    try:
        pagamento = sdk.payment().get(payment_id)
        status = pagamento["response"]["status"]

        pag = leituras_orm.pagamento_por_mp_payment_id(
            payment_id,
            lambda: (supabase.table('pagamentos').select('*')
                     .eq('mp_payment_id', payment_id).limit(1)
                     .execute().data or [{}])[0] or {})
        if not pag:
            return render(request, '403.html', status=403)
        mudou = escritas_orm.atualizar_status_pagamento(
            payment_id, status,
            lambda dados: _atualizar_status_supabase(
                payment_id, dados))
        if mudou and pag.get('aluno'):
            _notificar(request, [('admin', None)],
                       'pagamento_status', 'Status do pagamento atualizado',
                       f"Mensalidade do aluno {pag.get('aluno')}: status {status}.",
                       'pagamento', None)

        # ✅ Redireciona para o perfil do aluno depois de atualizar
        cod_aluno = request.GET.get('cod_aluno')
        return redirect('perfil', cod_aluno=cod_aluno)
    except Exception as e:
        logger.exception("Erro ao atualizar status do pagamento %s", payment_id)
        return JsonResponse({"error": "Nao foi possivel atualizar o status do pagamento agora."}, status=400)
   
def consultar_planos_supabase():
    """Planos pelo ORM quando configurado; senao, direto do Supabase.

    O nome historico fica para nao mexer nos chamadores nesta etapa.
    """
    try:
        return leituras_orm.planos(
            lambda: supabase.table('planos').select('*').order('id')
            .execute().data or [])
    except Exception:
        logger.exception('Falha ao buscar planos')
        return []
