"""Treinos: treino, exercicio, avaliacao e catalogo de GIFs.

Exercicio concluido pelo aluno e definitivo; instrutor so
mexe nos alunos dele.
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
from ..core.base import API_TIMEOUT, BASE_URL, FUSO_SP, _api_treinos_aluno, _erro_api, _hoje_sp, _log_erro_api, _parse_data, api, logger, nome_completo, pode_agir_como_aluno, pode_ver_aluno, pode_ver_instrutor, so_instrutor, status_bool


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
                resp = base.supabase.table('treino').select(colunas) \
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
            lambda: (base.supabase.table('exercicio')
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
            lambda: base.supabase.table('exercicio')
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
            lambda: base.supabase.table('treino')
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
                    lambda: (base.supabase.table('exercicio')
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
        linha_exercicio = base._linha('exercicio', 'cod_exercicio', cod_exercicio)
        linha_treino = base._linha(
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
            linha_aluno = base._linha('aluno', 'cod_aluno', cod_aluno)
            nome_aluno = nome_completo(linha_aluno.get('nome'), linha_aluno.get('sobrenome')) or 'Aluno'
            if conclusao is True:
                base._notificar(request, [('instrutor', linha_aluno.get('Cod_instrutor')), ('admin', None)],
                           'treino_concluido', 'Treino concluído',
                           f"{nome_aluno} concluiu todos os exercícios de um treino.",
                           'aluno', cod_aluno)
            else:
                base._notificar(request, [('instrutor', linha_aluno.get('Cod_instrutor')), ('admin', None)],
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

            if not base.aluno_do_instrutor(request, int(cod_aluno)):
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
            base._notificar(request, [('aluno', int(cod_aluno)), ('admin', None)],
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
            lambda: base._api_dados(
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

        if not base.aluno_do_instrutor(request, int(cod_aluno)):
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
                base.supabase.table('treino').update(
                    {'criado_em': datetime.now(FUSO_SP).isoformat()}
                ).eq('cod_treino', cod).execute()
            except Exception:
                pass
            return cod

        cod_treino = escritas_orm.criar_treino(
            treino_payload, fallback_api)

        base._notificar(request, [('aluno', int(cod_aluno)), ('admin', None)],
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
            if not base.treino_do_instrutor(request, ex.get('cod_treino')):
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

        linha_treino = base._linha('treino', 'cod_treino', exercicios[0].get('cod_treino'))
        base._notificar(request, [('aluno', linha_treino.get('cod_aluno')), ('admin', None)],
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
