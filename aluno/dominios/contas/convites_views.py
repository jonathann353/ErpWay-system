"""Aceite do convite de primeiro acesso, visao HTTP fina.

A regra (uso unico, transacao, estados recusados, B02) mora
em ``servicos_convite.py``; aqui ficam template, sessao e
redirect (Fase 3).
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from ..core import dispositivos
from . import servicos_convite
from .servicos_convite import (  # noqa: F401  (compatibilidade)
    PAPEIS_ROTULOS,
    _AceiteRecusado,
    _chave_tentativas,
    _contexto,
    _contexto_primeiro_acesso,
    _estado,
    _estado_primeiro_acesso,
    _registrar_tentativa,
    _registro_primeiro_acesso,
    _status_ativo,
    _sugestao_username,
    _tentativas_excedidas,
)


def _traduzir(request, resultado):
    if 'contexto' in resultado.dados:
        return render(request, "plataforma/convite_aceitar.html",
                      resultado.dados['contexto'],
                      status=resultado.dados.get('status', 200))
    request.session.flush()
    for chave, valor in resultado.dados['sessao'].items():
        request.session[chave] = valor
    messages.success(request, resultado.mensagem)
    resposta = redirect(resultado.dados['destino'],
                        *resultado.dados['args'])
    return dispositivos.vincular_primeiro_acesso(request, resposta)


@never_cache
def convite_aceitar(request, token):
    dados = request.POST if request.method == "POST" else None
    return _traduzir(request, servicos_convite.aceitar_convite_responsavel(
        token, dados, request.META.get("REMOTE_ADDR")))


@never_cache
def convite_primeiro_acesso_aceitar(request, token):
    dados = request.POST if request.method == "POST" else None
    return _traduzir(
        request, servicos_convite.aceitar_convite_primeiro_acesso(
            token, dados, request.META.get("REMOTE_ADDR")))
