"""Academia, visao do instrutor: dashboard dos alunos dele.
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



from ..core import base
from ..academia.views_admin import _preparar_aulas_experimentais
from ..core.base import BASE_URL, _completar, _foto_url, _hoje_sp, _log_erro_api, _parse_data, limpar_none, logger, pode_ver_instrutor, status_texto
from ..pagamentos.views import consultar_planos_supabase
from ..treinos.views import _dia_criacao_treino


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
                resp = base.supabase.table('treino').select(colunas) \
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
            lambda: base.supabase.table('avaliacao_fisica')
            .select('id, data_avaliacao, cod_aluno, academia_id')
            .eq('cod_instrutor', cod_instrutor)
            .order('data_avaliacao', desc=True).execute().data or [])

    # Buscas independentes em paralelo. O nome do instrutor vem da
    # tabela (1 linha), nao mais da lista inteira da API no Render.
    _buscas = base._paralelo(
        alunos=lambda: leituras_orm.alunos_do_instrutor(
            cod_instrutor,
            lambda: base._api_dados(
                f'{BASE_URL}/alunos/do/instrutor/{cod_instrutor}',
                chave='alunos', vazio_404=True)),
        instrutor=lambda: base._linhas_supabase('instrutor', 'cod_instrutor', [cod_instrutor]),
        treinos=_treinos_instrutor,
        avaliacoes=_avaliacoes_instrutor,
        agenda=lambda: leituras_orm.aulas_experimentais(
            lambda: base.supabase.table('aulas_experimentais').select('*')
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
            lambda: base.supabase.table('treino')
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
    _extras = base._paralelo(
        linhas=lambda: base._linhas_supabase('aluno', 'cod_aluno', ids_alunos),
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
