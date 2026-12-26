"""Plataforma: login, dashboard e 2FA do dono, fina (Fase 3).

A regra mora em ``servicos_dono.py``; aqui ficam gate,
sessao e template.
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from ..contas import autenticacao
from . import servicos_dono
from .base_dono import _gate, _ip
from .servicos_dono import (  # noqa: F401  (compatibilidade)
    ACOES_ROTULOS,
    CATEGORIAS_AUDITORIA,
    CONVITE_DIAS,
    STATUS_ROTULOS,
    TABELAS_PLATAFORMA,
    TRIAL_DIAS,
)


@never_cache
def dono_login(request):
    """Login proprio do dono da plataforma (/dono/login/)."""
    if request.session.get("papel") == \
            autenticacao.PAPEL_DONO_PLATAFORMA \
            and autenticacao.eh_dono_plataforma(
                request.session.get("username")):
        return redirect("dono_dashboard")
    dados = request.POST if request.method == "POST" else None
    resultado = servicos_dono.autenticar_dono(
        dados, request.session.get("dono_2fa_pendente"),
        request.META.get("REMOTE_ADDR"))
    if "sessao" in resultado.dados:
        username = resultado.dados.get("limpar_falhas")
        if username:
            autenticacao.login_limpar_falhas(
                request.META.get("REMOTE_ADDR"), username)
            autenticacao.login_limpar_falhas(
                request.META.get("REMOTE_ADDR"), username,
                area="dono-2fa")
        request.session.flush()
        for chave, valor in resultado.dados["sessao"].items():
            request.session[chave] = valor
        return redirect("dono_dashboard")
    if resultado.dados.get("limpar_sessao"):
        request.session.flush()
    if resultado.dados.get("pendente"):
        request.session["dono_2fa_pendente"] = \
            resultado.dados["pendente"]
    return render(request, "plataforma/login_dono.html",
                  resultado.dados["contexto"],
                  status=resultado.dados.get("status", 200))


@require_POST
def dono_logout(request):
    """Sair da area do dono limpa a sessao inteira."""
    request.session.flush()
    return render(request, "animacao_fechamento.html",
                  {"destino": "/dono/login/"})


@never_cache
def dono_dashboard(request):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    contexto, consumir_erro = servicos_dono.contexto_dashboard(
        usuario, request.GET,
        request.session.get("dono_formulario_erro"))
    if consumir_erro:
        request.session.pop("dono_formulario_erro", None)
    return render(
        request, "plataforma/dono.html", contexto,
        status=503 if contexto.get("plataforma_transitoria") else 200)


@never_cache
def dono_dois_fatores(request):
    """Ativar/confirmar/desativar o 2FA da conta do dono (B07).

    Unica tela do dono sem exigir 2FA ativo (M04): e onde ele
    ativa. Dashboard e acoes passam pelo gate completo.
    """
    usuario, recusa = _gate(request, exigir_2fa=False)
    if recusa is not None:
        return recusa
    dados = request.POST if request.method == "POST" else None
    resultado = servicos_dono.dois_fatores_dono(
        usuario, dados, _ip(request))
    if resultado.dados.get("redirect"):
        messages.success(request, resultado.mensagem)
        return redirect(resultado.dados["redirect"])
    return render(request, "plataforma/dois_fatores.html",
                  resultado.dados["contexto"])
