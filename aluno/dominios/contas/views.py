"""Contas: login, logout, cadastro fechado e convite emitido.

Visao HTTP fina (Fase 3): a regra mora em ``servicos.py``;
aqui ficam sessao, template e redirect. O aceite do convite
fica em ``convites_views``.
"""

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from ..core import base, dispositivos
from ..core.base import limpar_none, so_admin
from ..core.servicos import ErroDominio
from . import convites, servicos
from .servicos import (  # noqa: F401  (compatibilidade)
    LOGIN_BLOQUEIO,
    LOGIN_ERRO_GENERICO,
    _academia_operante,
    _conta_ativa,
    _login_bloqueado,
    _login_chave_tentativas,
    _login_limpar_falhas,
    _login_registrar_falha,
    _vinculo_admin,
)


@require_POST
def logout_view(request):
    # Seguranca primeiro: a sessao encerra ja; a animacao de
    # fechamento (10s, pulavel) vem depois, sem atrasa-la.
    request.session.flush()
    return render(request, 'animacao_fechamento.html',
                  {'destino': reverse('login')})


def login_view(request):
    if request.method == 'POST':
        try:
            resultado = servicos.autenticar(
                request.POST.get('username'),
                request.POST.get('password'),
                request.META.get('REMOTE_ADDR'))
        except ErroDominio as erro:
            if erro.dados.get('limpar_sessao'):
                request.session.flush()
            if erro.dados.get('mensagem_redirect'):
                messages.error(request, erro.mensagem)
                return redirect('login')
            return render(request, 'accounts/login.html',
                          {'error': erro.mensagem},
                          status=erro.status)
        request.session.flush()
        for chave, valor in resultado.dados['sessao'].items():
            request.session[chave] = valor
        # Animacao pos-login por papel antes da tela destino;
        # o destino real fica guardado na sessao (uso unico).
        request.session['animacao_destino'] = reverse(
            resultado.dados['destino'], args=resultado.dados['args'])
        resposta = redirect('bem_vindo')
        return dispositivos.vincular_primeiro_acesso(request, resposta)
    return render(request, 'accounts/login.html')


def register_view(request):
    """Cadastro publico fechado (B02): acesso somente por convite.

    A rota continua existindo so para explicar o caminho certo.
    Nenhuma conta nasce aqui -- nem ativa, nem orfa aproveitavel --
    porque e-mail digitado sem verificacao permitia registrar o
    e-mail de outra pessoa e depois entrar como ela.
    """
    return render(request, "accounts/register.html", status=410)


def _sessao_tenant(request, registro):
    for chave, valor in servicos._dados_tenant(registro).items():
        request.session[chave] = valor


def _ator_usuario(request):
    return servicos._ator_usuario(request.session.get('user_id'))


def _auditar_primeiro_acesso(request, acao, papel, codigo, detalhes):
    servicos._auditar_primeiro_acesso(
        request.session.get('academia_id'),
        request.session.get('user_id'),
        limpar_none(request.session.get('username')),
        acao, papel, codigo, detalhes)


def _revogar_convite_primeiro_acesso(request, papel, codigo):
    return servicos.revogar_convite_primeiro_acesso(
        request.session.get('academia_id'),
        request.session.get('user_id'),
        limpar_none(request.session.get('username')), papel, codigo)


def _revogar_convite_se_mudou(request, papel, codigo, antes, dados):
    """Troca de e-mail ou inativacao invalida convite pendente."""
    servicos.revogar_convite_se_mudou(
        request.session.get('academia_id'),
        request.session.get('user_id'),
        limpar_none(request.session.get('username')),
        papel, codigo, antes, dados)


def enviar_convite_primeiro_acesso(request, papel, codigo):
    """Admin emite/reenvia convite de aluno/instrutor (modal).

    Sem impersonacao: a acao vive na area do admin. Sucesso
    fecha o modal; erro reabre com o e-mail digitado.
    """
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if papel not in convites.PAPEIS_PRIMEIRO_ACESSO:
        return HttpResponse(status=404)
    if request.method != 'POST':
        return redirect('dashboard')
    try:
        resultado = servicos.enviar_convite_primeiro_acesso(
            base.contexto_operacao(request), papel, codigo,
            request.POST.get('email'),
            request.build_absolute_uri('/').rstrip('/'))
    except ErroDominio as erro:
        request.session['convite_primeiro_acesso_erro'] = {
            'papel': erro.dados.get('papel', papel),
            'codigo': erro.dados.get('codigo', codigo),
            'nome': erro.dados.get('nome', ''),
            'email': erro.dados.get('email', ''),
            'mensagem': erro.mensagem,
        }
        return redirect('dashboard')
    nivel = resultado.dados.get('nivel', 'success')
    getattr(messages, nivel)(request, resultado.mensagem)
    return redirect('dashboard')
