"""Academia, visao do admin fina (Fase 3).

Admin gerencia aluno/instrutor/plano/agenda da propria
academia sem entrar no perfil de ninguem (sem impersonacao).
A regra mora em ``servicos.py``; aqui so autoriza, le o POST
e traduz Resultado/ErroDominio nas mesmas mensagens,
redirects e 403 de antes.
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from ..contas.views import (
    _revogar_convite_primeiro_acesso, _revogar_convite_se_mudou,
)
from ..core import base
from ..core.base import pode_agir_como_aluno, so_admin, so_instrutor
from ..core.decorators import login_required_custom
from ..core.servicos import ErroDominio
from . import servicos
from .servicos import (  # noqa: F401
    _excluir_com_fallback, _preparar_aulas_experimentais,
)


def _contexto(request):
    return base.contexto_operacao(request, modulos={
        'aulas_experimentais': base._modulo_ativo(
            request, 'aulas_experimentais'),
    })


def _traduzir(request, resultado, destino, destino_kwargs=None):
    if resultado.mensagem:
        nivel = resultado.dados.get('nivel', 'success')
        getattr(messages, nivel)(request, resultado.mensagem)
    return redirect(destino, **(destino_kwargs or {}))


def _erro(request, erro, destino, destino_kwargs=None):
    if erro.status == 403 and not erro.mensagem:
        return render(request, '403.html', status=403)
    messages.error(request, erro.mensagem)
    return redirect(destino, **(destino_kwargs or {}))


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
    try:
        resultado = servicos.editar_aluno(
            _contexto(request), cod_aluno, request.POST,
            eh_admin, eh_proprio_aluno,
            lambda papel, codigo, antes, dados:
                _revogar_convite_se_mudou(
                    request, papel, codigo, antes, dados))
    except ErroDominio as erro:
        return _erro(request, erro, destino, destino_kwargs)
    return _traduzir(request, resultado, destino, destino_kwargs)


def editar_instrutor(request, cod_instrutor):
    """Admin edita o instrutor a partir da área dele (modal)."""
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    try:
        resultado = servicos.editar_instrutor(
            _contexto(request), cod_instrutor, request.POST,
            lambda papel, codigo, antes, dados:
                _revogar_convite_se_mudou(
                    request, papel, codigo, antes, dados))
    except ErroDominio as erro:
        return _erro(request, erro, 'dashboard')
    return _traduzir(request, resultado, 'dashboard')


def excluir_aluno(request, cod_aluno):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    try:
        resultado = servicos.excluir_aluno(
            _contexto(request), cod_aluno,
            lambda papel, codigo: _revogar_convite_primeiro_acesso(
                request, papel, codigo))
    except ErroDominio as erro:
        return _erro(request, erro, 'dashboard')
    return _traduzir(request, resultado, 'dashboard')


def excluir_instrutor(request, cod_instrutor):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != "POST":
        return redirect('dashboard')
    try:
        resultado = servicos.excluir_instrutor(
            _contexto(request), cod_instrutor,
            lambda papel, codigo: _revogar_convite_primeiro_acesso(
                request, papel, codigo))
    except ErroDominio as erro:
        return _erro(request, erro, 'dashboard')
    return _traduzir(request, resultado, 'dashboard')


def cadastrar_aluno(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method == 'POST':
        try:
            resultado = servicos.cadastrar_aluno(
                _contexto(request), request.POST)
        except ErroDominio as erro:
            return _erro(request, erro, 'dashboard')
        return _traduzir(request, resultado, 'dashboard')
    return redirect('dashboard')


def graficos(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    return render(request, 'aluno/dashboard.html', servicos.dados_graficos())


@login_required_custom
@never_cache
def dashboard(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    erros, contexto = servicos.dados_dashboard()
    for erro in erros:
        messages.error(request, erro)
    # Erro no modal de convite reabre com o e-mail digitado.
    contexto['convite_reabrir'] = request.session.pop(
        'convite_primeiro_acesso_erro', None)
    return render(request, 'aluno/dashboard.html', contexto)


def cadastrar_instrutor(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    try:
        resultado = servicos.cadastrar_instrutor(
            _contexto(request), request.POST)
    except ErroDominio as erro:
        return _erro(request, erro, 'dashboard')
    return _traduzir(request, resultado, 'dashboard')


def gerenciar_plano(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    try:
        resultado = servicos.gerenciar_plano(
            _contexto(request), request.POST)
    except ErroDominio as erro:
        return _erro(request, erro, 'dashboard')
    return _traduzir(request, resultado, 'dashboard')


def agendar_aula_experimental(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    try:
        resultado = servicos.agendar_aula_experimental(
            _contexto(request), request.POST)
    except ErroDominio as erro:
        return _erro(request, erro, 'dashboard')
    return _traduzir(request, resultado, 'dashboard')


def presenca_aula_experimental(request, aula_id):
    """Admin ou instrutor responsavel marca presenca/falta.

    Cada um a partir da propria area; o servico confere o
    dono da aula e avisa o outro lado.
    """
    if so_admin(request):
        destino, kwargs = 'dashboard', {}
    elif so_instrutor(request):
        destino = 'dashboard_instrutor'
        kwargs = {'cod_instrutor': request.session.get(
            'cod_instrutor')}
    else:
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect(destino, **kwargs)
    try:
        resultado = servicos.registrar_presenca_aula(
            _contexto(request), aula_id,
            request.POST.get('resultado'))
    except ErroDominio as erro:
        return _erro(request, erro, destino, kwargs)
    return _traduzir(request, resultado, destino, kwargs)


def converter_aula_experimental(request, aula_id):
    """Admin converte o visitante em aluno pelo modal."""
    if not so_admin(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return redirect('dashboard')
    try:
        resultado = servicos.converter_aula_em_aluno(
            _contexto(request), aula_id, request.POST)
    except ErroDominio as erro:
        return _erro(request, erro, 'dashboard')
    return _traduzir(request, resultado, 'dashboard')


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
