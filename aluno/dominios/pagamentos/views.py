"""Pagamentos: Pix manual, webhook e faturamento.

Valor nasce do plano no servidor; webhook assinado nunca
aprova pelo payload (B06).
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
from ..core.base import formatar_brl, limpar_none, logger, nome_completo, pode_agir_como_aluno, so_admin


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
        resp = base.supabase.table('pagamentos') \
            .select('aluno, valor, status, criado_em, academia_id') \
            .order('criado_em', desc=True) \
            .range(inicio, inicio + tamanho_pagina - 1).execute()
        pagina = resp.data or []
        linhas.extend(pagina)
        if len(pagina) < tamanho_pagina:
            return linhas
        inicio += tamanho_pagina


def plano_atual_do_aluno(cod_aluno):
    """Plano vigente lido do banco (Cod_plano + planos via ORM).

    A mensalidade exibida nao pode vir do ultimo pagamento: se o admin
    troca o plano, o banco muda na hora e a tela do aluno tem que
    mostrar o plano/valor novos, igual ao Pix, que ja le do banco.
    """
    try:
        linha = leituras_orm.aluno_por_id(
            cod_aluno,
            lambda: (base.supabase.table('aluno').select('Cod_plano, academia_id')
                     .eq('cod_aluno', cod_aluno)
                     .execute().data or [{}])[0] or {})
        cod_plano = linha.get('Cod_plano')
        if not cod_plano:
            return {}
        plano = leituras_orm.plano_por_id(
            cod_plano,
            lambda: (base.supabase.table('planos').select('*')
                     .eq('id', cod_plano).execute().data or [{}])[0] or {})
        if not plano:
            return {'Cod_plano': cod_plano}
        return {'Cod_plano': cod_plano, 'plano_nome': limpar_none(plano.get('nome')),
                'valor_mensalidade': plano.get('valor_mensal'),
                'valor_mensalidade_fmt': formatar_brl(plano.get('valor_mensal'))}
    except Exception:
        logger.exception('Falha ao buscar plano atual do aluno %s', cod_aluno)
        return {}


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
    query = base.supabase.table('pagamentos').update(dados).eq(
        'mp_payment_id', str(mp_payment_id))
    if atuais:
        query = query.in_('status', atuais)
    return query.execute()


def _cancelar_pix_no_mercado_pago(mp_payment_id):
    """Cancela no Mercado Pago. Retorna (ok, status_final)."""
    if not mp_payment_id or str(mp_payment_id).startswith('intencao:'):
        return True, 'cancelled'
    try:
        resp = base.sdk.payment().update(str(mp_payment_id), {"status": "cancelled"})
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
        atual = (base.sdk.payment().get(str(mp_payment_id)) or {}).get('response') or {}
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
        lambda: base.supabase.table('pagamentos').select('*')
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
            lambda: (base.supabase.table('pagamentos').select('*')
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
    linha_aluno = base._linha('aluno', 'cod_aluno', cod_aluno)
    nome_aluno = nome_completo(linha_aluno.get('nome'), linha_aluno.get('sobrenome')) or 'Aluno'
    base._notificar(request, [('admin', None)],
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

    if not base._modulo_ativo(request, 'pix_manual'):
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
    linha_aluno_pix = base._linha('aluno', 'cod_aluno', cod_aluno)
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
            resposta = base.supabase.table('pagamentos').insert(
                registro).execute()
            linhas = resposta.data or []
            return (linhas[0] if linhas else registro), True
        except Exception:
            existente = (base.supabase.table('pagamentos').select('*')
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
            pagamento_response = base.sdk.payment().create(
                pagamento_data, opcoes)
        except ImportError:
            pagamento_response = base.sdk.payment().create(pagamento_data)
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
            return (base.supabase.table('pagamentos')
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
            linha_aluno = base._linha('aluno', 'cod_aluno', cod_aluno)
            nome_aluno = nome_completo(
                linha_aluno.get('nome'),
                linha_aluno.get('sobrenome')) or 'Aluno'
            base._notificar(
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
            lambda mp_intencao: base.supabase.table('pagamentos').delete()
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
        from ...models_plataforma import AuditoriaPlataforma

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
        resposta = (base.sdk.payment().get(payment_id) or {}).get(
            'response') or {}
        status = pix_mod.normalizar_status(resposta.get('status'))
        if not status:
            return JsonResponse(
                {"error": "Status não encontrado"}, status=400)
        pag = leituras_orm.pagamento_por_mp_payment_id(
            payment_id,
            lambda: (base.supabase.table('pagamentos').select('*')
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
                linha_aluno = base._linha(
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
                            base.supabase.table('pagamentos').update({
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
                        lambda registro_supabase: base.supabase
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
                linha_aluno = base._linha(
                    'aluno', 'cod_aluno', pag.get('aluno'))
                nome_aluno = nome_completo(
                    linha_aluno.get('nome'),
                    linha_aluno.get('sobrenome')) or 'Aluno'
                aprovado = pix_mod.eh_aprovado(status)
                base._notificar(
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
        lambda: base.supabase.table('pagamentos').select("*")
        .eq("aluno", cod_aluno).execute().data or [])

    # Converter strings de criado_em para datetime
    for pag in pagamentos:
        if 'criado_em' in pag and pag['criado_em']:
            pag['criado_em'] = parser.parse(pag['criado_em'])

    aluno = leituras_orm.aluno_por_id(
        cod_aluno,
        lambda: base.supabase.table('aluno').select("*")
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
        pagamento = base.sdk.payment().get(payment_id)
        status = pagamento["response"]["status"]

        pag = leituras_orm.pagamento_por_mp_payment_id(
            payment_id,
            lambda: (base.supabase.table('pagamentos').select('*')
                     .eq('mp_payment_id', payment_id).limit(1)
                     .execute().data or [{}])[0] or {})
        if not pag:
            return render(request, '403.html', status=403)
        mudou = escritas_orm.atualizar_status_pagamento(
            payment_id, status,
            lambda dados: _atualizar_status_supabase(
                payment_id, dados))
        if mudou and pag.get('aluno'):
            base._notificar(request, [('admin', None)],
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
            lambda: base.supabase.table('planos').select('*').order('id')
            .execute().data or [])
    except Exception:
        logger.exception('Falha ao buscar planos')
        return []
