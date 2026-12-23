"""Academia, visao do admin: dashboard e gestao em modais.

Admin gerencia aluno/instrutor/plano/agenda da propria
academia sem entrar no perfil de ninguem (sem impersonacao).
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
from ..contas.views import _revogar_convite_primeiro_acesso, _revogar_convite_se_mudou
from ..core.base import API_TIMEOUT, FUSO_SP, _completar, _erro_api, _foto_url, _limite_alunos_atingido, _log_erro_api, _mensagem_limite, _nome_pessoa, _parse_data, api, limpar_none, logger, nome_completo, pode_agir_como_aluno, so_admin, status_bool, status_texto
from ..pagamentos.views import _todos_pagamentos_dashboard, consultar_planos_supabase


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
    if not eh_admin and not eh_proprio_aluno and not base.aluno_do_instrutor(request, cod_aluno):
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
    antes = base._linha('aluno', 'cod_aluno', cod_aluno)
    if not antes:
        return render(request, '403.html', status=403)
    if eh_admin:
        # Relacao cruzada recusada antes de qualquer escrita.
        if dados.get('Cod_instrutor') is not None and not base._linha(
                'instrutor', 'cod_instrutor',
                dados['Cod_instrutor']):
            return render(request, '403.html', status=403)
        if dados.get('Cod_plano') is not None and not base._linha(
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
            lambda dados_supabase: base.supabase.table("aluno")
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
            plano = base._linha('planos', 'id', dados.get('Cod_plano'))
            mudancas.append('plano alterado para ' + (limpar_none(plano.get('nome')) or 'novo plano'))
        if 'status' in dados and status_bool(antes.get('status')) != dados['status']:
            mudancas.append('status agora é ' + ('Ativo' if dados['status'] else 'Inativo'))
        if not mudancas:
            mudancas.append('dados do cadastro atualizados')
        nome_aluno = nome_completo(dados.get('nome'), dados.get('sobrenome') or antes.get('sobrenome'))
        destinatarios = [('aluno', cod_aluno), ('admin', None),
                         ('instrutor', antes.get('Cod_instrutor')),
                         ('instrutor', dados.get('Cod_instrutor', antes.get('Cod_instrutor')))]
        base._notificar(request, destinatarios, 'aluno_editado',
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
    antes = base._linha('instrutor', 'cod_instrutor', cod_instrutor)
    if not antes:
        return render(request, '403.html', status=403)
    try:
        escritas_orm.atualizar_instrutor(
            cod_instrutor, dados,
            lambda dados_supabase: base.supabase.table("instrutor")
            .update(dados_supabase).eq("cod_instrutor", cod_instrutor)
            .execute())
        _revogar_convite_se_mudou(
            request, 'instrutor', cod_instrutor, antes, dados)
        messages.success(request, 'Instrutor atualizado com sucesso!')
        base._notificar(request, [('instrutor', cod_instrutor)], 'instrutor_editado',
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
            base.supabase.table(tabela).delete().eq(coluna, codigo).execute()
            return 'excluido'
        except Exception:
            base.supabase.table(tabela).update(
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
    antes = base._linha('aluno', 'cod_aluno', cod_aluno)
    if not antes:
        return render(request, '403.html', status=403)
    ok, msg = _excluir_com_fallback("aluno", "cod_aluno", cod_aluno, 'Aluno')
    if ok:
        _revogar_convite_primeiro_acesso(request, 'aluno', cod_aluno)
    (messages.success if ok else messages.error)(request, msg)
    if ok:
        nome_aluno = nome_completo(antes.get('nome'), antes.get('sobrenome')) or 'Aluno'
        base._notificar(request, [('instrutor', antes.get('Cod_instrutor')),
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
    if not base._linha('instrutor', 'cod_instrutor', cod_instrutor):
        return render(request, '403.html', status=403)
    ok, msg = _excluir_com_fallback("instrutor", "cod_instrutor", cod_instrutor, 'Instrutor')
    if ok:
        _revogar_convite_primeiro_acesso(
            request, 'instrutor', cod_instrutor)
    (messages.success if ok else messages.error)(request, msg)
    if ok:
        base._notificar(request, [('instrutor', cod_instrutor)], 'instrutor_excluido',
                   'Cadastro de instrutor encerrado',
                   'A administração excluiu ou inativou seu cadastro de instrutor.',
                   'instrutor', cod_instrutor)
    return redirect('dashboard')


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

        if not base._linha('instrutor', 'cod_instrutor',
                      aluno['Cod_instrutor']):
            messages.error(
                request, 'Instrutor fora da sua academia.')
            return redirect('dashboard')
        if str(aluno.get('Cod_plano') or '').strip().isdigit() \
                and not base._linha('planos', 'id', aluno['Cod_plano']):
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
            base._notificar(request, [('instrutor', aluno.get('Cod_instrutor'))],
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
            lambda: base._api_dados(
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
    _buscas = base._paralelo(
        alunos=lambda: leituras_orm.alunos(
            lambda: base._api_dados(
                'https://api-flask-academia.onrender.com/listar/aluno')),
        instrutores=lambda: leituras_orm.instrutores(
            lambda: base._api_dados(
                'https://api-flask-academia.onrender.com/listar/instrutor')),
        pagamentos=_todos_pagamentos_dashboard,
        avaliacoes=lambda: leituras_orm.avaliacoes_cod_instrutor(
            lambda: base.supabase.table("avaliacao_fisica")
            .select("cod_instrutor, academia_id").limit(1000).execute().data or []),
        agenda=lambda: leituras_orm.aulas_experimentais(
            lambda: base.supabase.table("aulas_experimentais").select("*")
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
        linhas_instrutor = base._linhas_supabase(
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
    linhas_aluno = base._linhas_supabase(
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
        resp_novo = base.supabase.table("instrutor").insert(dados).execute()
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
        base._notificar(request, [('instrutor', novo_cod)], 'instrutor_novo',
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
        if plano_id and not base._linha('planos', 'id', plano_id):
            return render(request, '403.html', status=403)
        if plano_id:
            escritas_orm.salvar_plano(
                dados, plano_id,
                lambda dados_supabase: base.supabase.table("planos")
                .update(dados_supabase).eq("id", int(plano_id)).execute())
            messages.success(request, 'Plano atualizado com sucesso!')
            try:
                codigos = leituras_orm.codigos_alunos_do_plano(
                    int(plano_id),
                    lambda: [a.get('cod_aluno') for a in (
                        base.supabase.table('aluno').select('cod_aluno, academia_id')
                        .eq('Cod_plano', int(plano_id)).limit(500)
                        .execute().data or [])])
                base._notificar(request,
                           [('aluno', codigo) for codigo in codigos],
                           'plano_editado', 'Seu plano foi atualizado',
                           f"O plano {nome} agora custa R$ {valor_mensal:.2f} por mês.",
                           'plano', int(plano_id))
            except Exception:
                logger.exception('Falha ao notificar alunos do plano %s', plano_id)
        else:
            escritas_orm.salvar_plano(
                dados, None,
                lambda dados_supabase: base.supabase.table("planos")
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
    if not base._modulo_ativo(request, 'aulas_experimentais'):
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
    if not base._linha('instrutor', 'cod_instrutor', cod_instrutor):
        messages.error(request, 'Instrutor fora da sua academia.')
        return redirect('dashboard')
    if request.POST.get('cod_plano_interesse') and not base._linha(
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
        }, lambda dados_supabase: base.supabase.table("aulas_experimentais")
            .insert(dados_supabase).execute())
        messages.success(request, 'Aula experimental agendada com sucesso!')
        base._notificar(request, [('instrutor', int(cod_instrutor))],
                   'aula_experimental', 'Aula experimental agendada para você',
                   f"{nome} tem aula experimental em {data_aula} às {hora_aula} com você.",
                   'aula_experimental', None)
    except Exception:
        messages.error(request, 'Não foi possível agendar a aula experimental agora. Tente de novo em alguns minutos.')
    return redirect('dashboard')


def buscar_global(request):
    # Busca/filtros vivem no card Alunos da dashboard do admin.
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return redirect('dashboard')


def filtrar_alunos(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return redirect('dashboard')


def listar_instrutores(request):
    # A lista de instrutores vive na aba Instrutores da dashboard do admin.
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return redirect('dashboard')
