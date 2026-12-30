"""Telas das modalidades: aluno escolhe/autoriza/cancela."""

import json

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from ..core import base
from ..core.base import pode_agir_como_aluno, so_admin
from ..core.servicos import ErroDominio
from . import gateway as gateway_mod
from . import servicos_metodos


def _contexto(request):
    return base.contexto_operacao(request)


def _dados(request):
    if request.headers.get("Content-Type", "").startswith(
            "application/json"):
        try:
            return json.loads(request.body or b"{}")
        except Exception:
            return {}
    return request.POST


def metodos_pagamento(request, cod_aluno):
    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, "403.html", status=403)
    contexto = _contexto(request)
    historico = servicos_metodos.historico_aluno(
        contexto.academia_id, cod_aluno)
    resumo = gateway_mod.resumo_para_admin(contexto.academia_id)
    from .servicos import plano_atual_do_aluno
    plano = plano_atual_do_aluno(cod_aluno) or {}
    for cobranca in historico["cobrancas"]:
        expira = servicos_metodos.expira_em_cobranca(cobranca) \
            if cobranca.status == "pendente" else None
        cobranca.expira_em_iso = (
            expira.isoformat() if expira else "")
    from .vencimento import config_academia, dia_efetivo
    linha_aluno = base._linha("aluno", "cod_aluno", cod_aluno) or {}
    dia_vencimento_aluno = dia_efetivo(
        linha_aluno,
        config_academia(contexto.academia_id,
                        academia=contexto.academia))
    cartao_salvo = next(
        (a for a in historico["assinaturas"]
         if a.metodo == "cartao_recorrente"
         and a.status != "cancelada"), None)
    return render(request, "pagamento_metodos.html", {
        "cod_aluno": cod_aluno,
        "valor_mensalidade": plano.get("valor_mensalidade_fmt"),
        "valor_numero": plano.get("valor_mensalidade") or "",
        "plano_nome": plano.get("plano_nome"),
        "cartao_salvo": cartao_salvo,
        "dia_vencimento_aluno": dia_vencimento_aluno,
        "metodos": {m["nome"]: m for m in resumo["metodos"]},
        "public_key": resumo["public_key"],
        "conta_conectada": resumo["origem"] == "academia",
        "gateway": resumo["gateway"],
        "assinaturas": historico["assinaturas"],
        "cobrancas": historico["cobrancas"],
        "aguarda_0020": historico["aguarda_0020"],
    })


def _acao(request, cod_aluno, funcao):
    if not pode_agir_como_aluno(request, cod_aluno):
        return JsonResponse({"error": "Não autorizado."}, status=403)
    try:
        resultado = funcao(_contexto(request), cod_aluno,
                           _dados(request))
    except ErroDominio as erro:
        return JsonResponse({"error": erro.mensagem},
                            status=erro.status)
    corpo = dict(resultado.dados)
    corpo["mensagem"] = resultado.mensagem
    return JsonResponse(corpo)


@require_POST
def autorizar_cartao(request, cod_aluno):
    return _acao(request, cod_aluno,
                 servicos_metodos.autorizar_cartao_recorrente)


@require_POST
def autorizar_pix_automatico(request, cod_aluno):
    return _acao(request, cod_aluno,
                 servicos_metodos.autorizar_pix_automatico)


@require_POST
def pagar_parcelado(request, cod_aluno):
    return _acao(request, cod_aluno,
                 servicos_metodos.pagar_cartao_parcelado)


@require_POST
def emitir_boleto(request, cod_aluno):
    return _acao(request, cod_aluno,
                 servicos_metodos.emitir_boleto_hibrido)


@require_POST
def cancelar_assinatura(request, cod_aluno, assinatura_id):
    if not pode_agir_como_aluno(request, cod_aluno) \
            and not so_admin(request):
        return JsonResponse({"error": "Não autorizado."}, status=403)
    try:
        resultado = servicos_metodos.cancelar_assinatura(
            _contexto(request), cod_aluno, assinatura_id)
    except ErroDominio as erro:
        return JsonResponse({"error": erro.mensagem},
                            status=erro.status)
    return JsonResponse({"mensagem": resultado.mensagem})


@require_POST
def baixa_manual(request, cod_aluno):
    if not so_admin(request):
        return JsonResponse({"error": "Não autorizado."}, status=403)
    try:
        resultado = servicos_metodos.baixa_manual(
            _contexto(request), cod_aluno, _dados(request))
    except ErroDominio as erro:
        return JsonResponse({"error": erro.mensagem},
                            status=erro.status)
    return JsonResponse({"mensagem": resultado.mensagem,
                         **resultado.dados})


@require_POST
def cobrar_gateway(request, cod_aluno):
    return _acao(request, cod_aluno,
                 servicos_metodos.cobrar_via_gateway)


@require_POST
def cancelar_cobranca(request, cod_aluno, cobranca_id):
    """Cancela Pix/boleto/cartao pendente do proprio aluno."""
    return _acao(
        request, cod_aluno,
        lambda contexto, cod, _dados: (
            servicos_metodos.cancelar_cobranca(
                contexto, cod, cobranca_id)))
