"""Base compartilhada dos dominios (Fase 2).

Clientes externos (Supabase, Mercado Pago, API Flask), helpers
de leitura, formatadores, guardas de papel/tenant e
notificacoes. Papel e permissao, nao app: as guardas vivem
aqui e cada dominio as aplica nas suas views.
"""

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
from ..core.decorators import login_required_custom
from ..pagamentos.mercadopago_diag import cpf_valido, resumir_erro_mp, tipo_credencial
from ..contas import autenticacao
from ..contas import convites
from ..core import escritas_orm
from ..core import leituras_orm
from ..core import tenant
from ..pagamentos import pix as pix_mod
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


def limpar_none(valor):
    # A API/banco pode devolver o texto 'None'; nunca exibir isso como nome.
    if valor is None:
        return ''
    texto = str(valor).strip()
    return '' if texto.lower() in ('none', 'null', 'undefined') else texto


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

    from ...models_plataforma import Academia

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


def formatar_brl(valor):
    """Valor monetario pt-BR sem o simbolo: 350 -> '350,00'."""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return ''
    texto = f"{numero:,.2f}"  # 1,234.56
    return texto.replace(',', 'X').replace('.', ',').replace('X', '.')


##################instrutor########################
# URL base da API Flask hospedada no Render
BASE_URL = 'https://api-flask-academia.onrender.com'
