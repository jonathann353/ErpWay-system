"""Academia, visao do aluno: o proprio perfil.

Aluno ve so o que e dele: treino, avaliacao e faturamento.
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
from ..core.base import _api_aluno, _api_treinos_aluno, _completar, _foto_url, _log_erro_api, formatar_brl, limpar_none, logger, pode_ver_aluno, status_bool, status_texto
from ..pagamentos.views import plano_atual_do_aluno
from ..treinos.views import _catalogo_gifs, gif_do_exercicio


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
    _buscas = base._paralelo(
        aluno=lambda: leituras_orm.aluno_por_id(
            cod_aluno, lambda: _api_aluno(cod_aluno)),
        instrutores=lambda: leituras_orm.instrutores(
            lambda: base._api_dados(
                'https://api-flask-academia.onrender.com/listar/instrutor')),
        treinos=lambda: leituras_orm.treinos_do_aluno_com_exercicios(
            cod_aluno, lambda: _api_treinos_aluno(cod_aluno)),
        avaliacoes=lambda: leituras_orm.avaliacoes_do_aluno(
            cod_aluno,
            lambda: base._api_dados(
                f'https://api-flask-academia.onrender.com/avaliacoes/do/aluno/{cod_aluno}',
                chave='avaliacoes', vazio_404=True)),
        pagamentos=lambda: leituras_orm.pagamentos_do_aluno(
            cod_aluno,
            lambda: base.supabase.table('pagamentos').select("*")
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
        linha_aluno = base._linhas_supabase('aluno', 'cod_aluno', [cod_aluno]).get(cod_aluno, {})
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
                                        lambda: base.supabase.table('treino')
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
