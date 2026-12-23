"""Contas: login, logout, cadastro fechado e convite emitido.

O aceite do convite fica em ``convites_views``; aqui ficam a
sessao da academia e a emissao do primeiro acesso (B02).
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
from ..core.base import limpar_none, logger, nome_completo, so_admin, status_bool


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

    from ..contas import convites as _convites
    from ...models_plataforma import VinculoAcademia

    try:
        return VinculoAcademia.ativo_do_usuario(
            user_id, papel='admin', using=_convites.alias())
    except (DatabaseError, ValueError, TypeError):
        return None


def _academia_operante(academia_id):
    """True sem academia (legado) ou academia trial/ativa."""
    if not academia_id:
        return True
    from ...models_plataforma import Academia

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
        from ...models_plataforma import Academia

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
                lambda: (base.supabase.table("auth_user").select("*")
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
                            lambda: base.supabase.table("auth_user").update(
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
                        lambda: (base.supabase.table("instrutor")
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
                        lambda: (base.supabase.table("aluno")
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
    from ...models_plataforma import AuditoriaPlataforma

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
    registro = base._linha(papel, coluna, codigo)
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
                    lambda dados: base.supabase.table('aluno')
                    .update(dados).eq('cod_aluno', codigo).execute())
            else:
                escritas_orm.atualizar_instrutor(
                    codigo, {'email': email},
                    lambda dados: base.supabase.table('instrutor')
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
