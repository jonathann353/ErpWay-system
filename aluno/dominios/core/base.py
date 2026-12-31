"""Base compartilhada dos dominios (Fase 2).

Clientes externos (Supabase, Mercado Pago), helpers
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
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from supabase import create_client, Client
from zoneinfo import ZoneInfo

# Definido antes dos imports de dominio: quem importa este
# modulo no meio da inicializacao (import circular) ja
# encontra o fuso, em vez de ImportError de modulo parcial.
FUSO_SP = ZoneInfo('America/Sao_Paulo')

from ..core.decorators import login_required_custom
from ..pagamentos.mercadopago_diag import cpf_valido, resumir_erro_mp, tipo_credencial
from ..contas import autenticacao
from ..contas import convites
from ..core import escritas_orm
from ..core import leituras_orm
from ..core import tenant
from . import servicos_notificacoes
from .servicos import ContextoOperacao
from ..pagamentos import pix as pix_mod
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.cache import never_cache
from datetime import datetime
from django.contrib.auth.hashers import make_password, check_password
from django.contrib.auth import get_user_model
from django.core.validators import validate_email
from django.db import (
    DatabaseError, IntegrityError, connections, transaction)
from django.core.exceptions import ValidationError
from django.core.cache import cache
from xml.sax.saxutils import escape as xml_escape




sdk = mercadopago.SDK(settings.MERCADO_PAGO_ACCESS_TOKEN)


supabase: Client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)


def _fallback_linhas(tabela, filtros=None, ordem=None):
    """Fallback de leitura direto no Supabase (Fase 4).

    So roda sem ORM configurado ou se a leitura ORM falhar.
    Le a linha inteira, como o ORM; o pos-filtro de tenant de
    leituras_orm continua valendo sobre o resultado (B05).
    Erro sobe para a degradacao que cada tela ja tinha.
    """
    query = supabase.table(tabela).select('*')
    for coluna, valor in (filtros or {}).items():
        query = query.eq(coluna, valor)
    if ordem:
        coluna, descendente = ordem
        query = query.order(coluna, desc=descendente)
    return query.execute().data or []


def _fallback_aluno(cod_aluno):
    linhas = _fallback_linhas('aluno', {'cod_aluno': cod_aluno})
    return linhas[0] if linhas else {}


def _fallback_treinos_aluno(cod_aluno):
    """Treinos com exercicios no formato das telas, via Supabase.

    Mesmo formato da leitura ORM; academia_id tambem no nivel
    do item para o pos-filtro de tenant enxergar o dono.
    Aluno sem treino devolve lista vazia, nunca erro.
    """
    treinos = _fallback_linhas(
        'treino', {'cod_aluno': cod_aluno},
        ordem=('data_inicio', True))
    if not treinos:
        return []
    exercicios = (supabase.table('exercicio').select('*')
                  .in_('cod_treino',
                       [t.get('cod_treino') for t in treinos])
                  .execute().data or [])
    por_treino = {}
    for exercicio in exercicios:
        por_treino.setdefault(
            exercicio.get('cod_treino'), []).append(exercicio)
    return [
        {'academia_id': treino.get('academia_id'),
         'treino': {**treino,
                    'exercicios': por_treino.get(
                        treino.get('cod_treino'), [])}}
        for treino in treinos
    ]


def _log_erro_consulta(mensagem, erro):
    """Falha de consulta vira uma linha de log, sem dado pessoal."""
    logger.warning('%s (%s)', mensagem, type(erro).__name__)


def _paralelo(**tarefas):
    """Executa buscas independentes ao mesmo tempo.

    Antes cada tela somava os tempos de cada busca em fila. Em
    paralelo o tempo da pagina vira o da chamada mais lenta, nao
    a soma de todas. Excecao de uma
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
        finally:
            # Conexao do Django e por thread: a thread do pool
            # morre no fim da requisicao e, sem fechar aqui, a
            # conexao TLS com o pooler do Supabase vazava a cada
            # tela (3 por dados_perfil). Acumulando, o pooler
            # derrubava/recusava e a leitura ORM caia no fallback
            # com OperationalError frequente (2026-12-28).
            try:
                connections.close_all()
            except Exception:
                pass
    # Tenant da requisicao precisa atravessar para as threads,
    # senao a busca paralela leria sem escopo (B01). Um Context
    # por tarefa: o mesmo Context nao pode ser entered por duas
    # threads ao mesmo tempo (RuntimeError na maquina do dono,
    # 2026-12-23, nas tres telas antes das migrations).
    with ThreadPoolExecutor(max_workers=min(3, len(tarefas))) as ex:
        futuros = {nome: ex.submit(
                       contextvars.copy_context().run, rodar, fn)
                   for nome, fn in tarefas.items()}
        return {nome: f.result() for nome, f in futuros.items()}


logger = logging.getLogger(__name__)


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
    nome = limpar_none(nome)
    sobrenome = limpar_none(sobrenome)
    if not sobrenome:
        return nome
    if not nome:
        return sobrenome
    # Cadastro antigo guardava o nome inteiro em ``nome`` e o
    # sobrenome tambem: nao duplicar ("Maria Silva Silva").
    if nome.casefold() == sobrenome.casefold() or \
            nome.casefold().endswith(' ' + sobrenome.casefold()):
        return nome
    return f'{nome} {sobrenome}'


def status_bool(valor):
    """Status canonico: boolean na tabela aluno/instrutor.

    Aceita os formatos que ja circularam entre banco e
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
    precisa completar campos; com ORM as linhas ja vem completas
    da tabela.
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
    return foto if foto.startswith(('https://', '/')) and not foto.startswith('//') else ''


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


def contexto_operacao(request, modulos=None):
    """Contexto explicito p/ servico: tenant, ator e notificacao.

    A view monta; o servico nao ve request. ``modulos`` permite
    a view passar a flag ja lida (mesma fonte de _modulo_ativo).
    """
    return ContextoOperacao(
        academia=_academia_sessao(request),
        ator=_ator(request),
        usuario_id=request.session.get('user_id'),
        username=limpar_none(request.session.get('username')),
        notificar=lambda *args, **kwargs: _notificar(
            request, *args, **kwargs),
        modulos=dict(modulos or {}),
        base_url=request.build_absolute_uri('/').rstrip('/'),
        tenant_vinculado=bool(request.session.get('academia_id')),
    )


def _modulo_ativo(request, nome):
    """Flag da academia governa; erro em tenant vinculado fecha.

    Somente o legado realmente sem academia_id mantém o padrão
    histórico ligado. Sessão vinculada sem academia legível ou
    flag ilegível é fail-closed (M02), sobretudo em cobrança.
    """
    academia = _academia_sessao(request)
    if academia is None:
        return not bool(request.session.get('academia_id'))
    try:
        return bool(academia.modulo_ativo(nome))
    except Exception:
        logger.exception('Falha ao ler modulo %s da academia', nome)
        return False


def _alunos_ativos_agora():
    alunos = leituras_orm.alunos(lambda: _fallback_linhas('aluno'))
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
        'admin': 'Administração', 'instrutor': 'Instrutor',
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
    """Compatibilidade: regra em servicos_notificacoes.gravar."""
    contexto = contexto_operacao(request, modulos={
        'notificacoes': _modulo_ativo(request, 'notificacoes')})
    if ator is None:
        papel_ator, codigo_ator, _nome = contexto.ator
        if papel_ator in ('aluno', 'instrutor') and codigo_ator:
            # Nome da pessoa, nao o username: o card diz quem
            # fez. So aqui, ao notificar, para nao pesar nem
            # consumir leitura de quem so montou o contexto.
            nome_real = _nome_pessoa(
                papel_ator, f'cod_{papel_ator}', codigo_ator)
            if nome_real:
                contexto.ator = (papel_ator, codigo_ator, nome_real)
    return servicos_notificacoes.gravar(
        contexto, supabase, destinatarios, tipo, titulo, mensagem,
        entidade=entidade, entidade_codigo=entidade_codigo, ator=ator)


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
    return servicos_notificacoes._query(
        supabase, papel, codigo, operacao)


def _formatar_notificacao(linha):
    return servicos_notificacoes.formatar(linha)


def notificacoes(request):
    """Polling do sino: lista, nao lidas e novidades desde um id."""
    papel, codigo = _destinatario_atual(request)
    if papel is None:
        return JsonResponse({'erro': 'Não autorizado.'}, status=403)
    try:
        desde = int(request.GET.get('desde') or 0)
    except (TypeError, ValueError):
        desde = 0
    desde = min(max(desde, 0), 10 ** 18)
    return JsonResponse(servicos_notificacoes.listar(
        supabase, papel, codigo, desde))


def notificacoes_lidas(request):
    """Marca como lidas (todas ou ids), so as do proprio destinatario."""
    if request.method != 'POST':
        return JsonResponse({'erro': 'Método não permitido.'}, status=405)
    papel, codigo = _destinatario_atual(request)
    if papel is None:
        return JsonResponse({'erro': 'Não autorizado.'}, status=403)
    try:
        from .validacao import corpo_json_objeto
        dados = corpo_json_objeto(request) if request.body else {}
    except ValueError:
        return JsonResponse({'erro': 'Dados inválidos.'}, status=400)
    return JsonResponse(servicos_notificacoes.marcar_lidas(
        supabase, papel, codigo, dados), status=200)


def formatar_brl(valor):
    """Valor monetario pt-BR sem o simbolo: 350 -> '350,00'."""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return ''
    texto = f"{numero:,.2f}"  # 1,234.56
    return texto.replace(',', 'X').replace('.', ',').replace('X', '.')

