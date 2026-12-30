"""Pagamentos, visao HTTP fina (Fase 3).

Autoriza, le a entrada, chama o servico e traduz
Resultado/ErroDominio na mesma resposta de antes. A regra
mora em ``servicos.py``.
"""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from ..core import base
from ..core.base import formatar_brl, pode_agir_como_aluno, so_admin
from ..core.servicos import ErroDominio
from . import servicos
from .servicos import (  # noqa: F401  (compatibilidade)
    STATUS_PIX_CANCELADO,
    STATUS_PIX_PENDENTE,
    _atualizar_status_supabase,
    _auditar_divergencia_pix,
    _cancelar_pix_local,
    _cancelar_pix_no_mercado_pago,
    _cancelar_pix_pendentes,
    _pagamentos_do_aluno,
    _todos_pagamentos_dashboard,
    _todos_pagamentos_dashboard_supabase,
    consultar_planos_supabase,
    plano_atual_do_aluno,
)


def assinatura_webhook_valida(request, payment_id):
    return servicos.assinatura_webhook_valida(
        request.headers, payment_id)


def _contexto(request):
    return base.contexto_operacao(
        request,
        modulos={'pix_manual': base._modulo_ativo(request, 'pix_manual')})


def cancelar_pagamento_pix(request, cod_aluno, mp_payment_id):
    if not pode_agir_como_aluno(request, cod_aluno):
        return JsonResponse({'error': 'Não autorizado.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Método não permitido.'}, status=405)
    try:
        resultado = servicos.cancelar_pix(
            _contexto(request), cod_aluno, mp_payment_id)
    except ErroDominio as erro:
        corpo = {'error': erro.mensagem}
        corpo.update(erro.dados)
        return JsonResponse(corpo, status=erro.status)
    return JsonResponse({
        'status': resultado.dados['status'],
        'mensagem': resultado.mensagem,
    })


def _resposta_pix(request, quer_json, cod_aluno, dados):
    if quer_json:
        return JsonResponse({
            'qr_code': dados['qr_code'],
            'qr_code_base64': dados['qr_code_base64'],
            'status': dados['status'],
            'valor': dados['valor'],
            'valor_fmt': formatar_brl(dados['valor']),
            'mp_payment_id': dados['mp_payment_id'],
            'cobranca_id': dados.get('cobranca_id'),
            'expira_em': dados.get('expira_em'),
        })
    return render(request, 'pagamento_qrcode.html', {
        'qr_code': dados['qr_code'],
        'qr_code_base64': dados['qr_code_base64'],
        'status': dados['status'],
        'valor': dados['valor'],
        'valor_fmt': formatar_brl(dados['valor']),
        'cod_aluno': cod_aluno,
        'mp_payment_id': dados['mp_payment_id'],
        'expira_em': dados.get('expira_em'),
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
    try:
        resultado = servicos.gerar_pix(
            _contexto(request), cod_aluno, request.POST)
    except ErroDominio as erro:
        return _erro_pix(
            request, quer_json, cod_aluno, erro.mensagem,
            status=erro.status)
    return _resposta_pix(request, quer_json, cod_aluno, resultado.dados)


@csrf_exempt
def webhook_gateway(request, gateway):
    """Webhook Asaas/PagBank/Pagar.me/Stripe/banco direto."""
    if request.method != "POST":
        return JsonResponse({"message": "Only POST allowed"},
                            status=400)
    import json as json_mod
    try:
        corpo = json_mod.loads(request.body or b"{}")
    except Exception:
        corpo = {}
    from . import servicos_metodos
    try:
        resultado = servicos_metodos.processar_webhook_gateway(
            gateway, corpo,
            {k.lower(): v for k, v in request.headers.items()},
            corpo_bruto=request.body or b"")
    except ErroDominio as erro:
        return JsonResponse({"error": erro.mensagem},
                            status=erro.status)
    return JsonResponse(resultado.dados)


@csrf_exempt
def webhook_mercadopago(request):
    if request.method != 'POST':
        return JsonResponse({"message": "Only POST allowed"}, status=400)
    try:
        resultado = servicos.processar_webhook(
            base.contexto_operacao(request), request.body, request.headers)
    except ErroDominio as erro:
        return JsonResponse({"error": erro.mensagem}, status=erro.status)
    return JsonResponse(resultado.dados)


def listar_pagamentos(request, cod_aluno):
    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)
    return render(
        request, 'dashboard_pagamentos.html',
        servicos.pagamentos_do_aluno(cod_aluno))


@require_POST
def atualizar_status_pagamento(request, payment_id):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    try:
        servicos.sincronizar_status(_contexto(request), payment_id)
    except ErroDominio as erro:
        if erro.status == 403 and not erro.mensagem:
            return render(request, '403.html', status=403)
        return JsonResponse({"error": erro.mensagem}, status=erro.status)
    return redirect('perfil', cod_aluno=request.POST.get('cod_aluno'))
