"""Treinos, visao HTTP fina (Fase 3).

Exercicio concluido pelo aluno e definitivo; instrutor so
mexe nos alunos dele. A regra mora em ``servicos.py``.
"""

import logging

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from ..core import base
from ..core.base import (
    pode_agir_como_aluno, pode_ver_aluno, pode_ver_instrutor,
    so_instrutor,
)
from ..core.servicos import ErroDominio
from ..core.validacao import corpo_json_objeto
from . import servicos
from .servicos import (  # noqa: F401  (compatibilidade)
    CATALOGO_GIF_BASE,
    _catalogo_gif_cache,
    _catalogo_gifs,
    _dia_criacao_treino,
    _gif_do_exercicio_sem_memo,
    _gif_memo,
    _norm_exercicio,
    _sincronizar_conclusao_treino,
    _tokens_exercicio,
    _treinos_semana,
    gif_do_exercicio,
)

logger = logging.getLogger(__name__)


def _erro_json(erro):
    corpo = {"message": erro.mensagem}
    corpo.update(erro.dados)
    return JsonResponse(corpo, status=erro.status)


def catalogo_exercicios(request):
    """Catalogo Way para instrutor/aluno, mesma origem (CSP)."""
    if request.session.get('papel') not in ('admin', 'instrutor', 'aluno'):
        return JsonResponse(
            {"message": "Acesso não autorizado."}, status=403)
    if request.method != "GET":
        return JsonResponse({"message": "Método não permitido."}, status=405)
    itens = servicos.catalogo_exercicios()
    return JsonResponse(
        {"exercicios": itens, "disponivel": bool(itens)})


def listar_treinos_do_aluno(request, cod_aluno):
    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)
    if request.method != "GET":
        return JsonResponse({"message": "Método não permitido."}, status=405)
    try:
        return JsonResponse(
            servicos.treinos_do_aluno(cod_aluno), safe=False)
    except ErroDominio as erro:
        return _erro_json(erro)


def atualizar_status(request, cod_exercicio, cod_aluno):
    if not pode_agir_como_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)
    if request.method == 'POST':
        status = request.POST.get('status') == 'on'
        try:
            resultado = servicos.marcar_exercicio(
                base.contexto_operacao(request),
                cod_exercicio, cod_aluno, status)
        except ErroDominio as erro:
            if erro.status == 403 and not erro.mensagem:
                return render(request, '403.html', status=403)
            messages.error(request, erro.mensagem)
            return redirect('perfil', cod_aluno=cod_aluno)
        nivel = resultado.dados.get('nivel', 'success')
        getattr(messages, nivel)(request, resultado.mensagem)
        return redirect('perfil', cod_aluno=cod_aluno)
    return render(request, 'aluno/perfil.html',
                  {'cod_exercicio': cod_exercicio, 'cod_aluno': cod_aluno})


def salvar_avaliacao(request, cod_instrutor):
    if not pode_ver_instrutor(request, cod_instrutor):
        return render(request, '403.html', status=403)
    if request.method == 'POST':
        try:
            resultado = servicos.salvar_avaliacao(
                base.contexto_operacao(request), cod_instrutor,
                request.POST,
                lambda cod_aluno: base.aluno_do_instrutor(
                    request, cod_aluno))
        except ErroDominio as erro:
            if erro.status == 403 and not erro.mensagem:
                return render(request, '403.html', status=403)
            messages.error(request, erro.mensagem)
            return redirect(
                'dashboard_instrutor', cod_instrutor=cod_instrutor)
        messages.success(request, resultado.mensagem)
        return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)
    messages.error(request, 'Método não permitido.')
    return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)


def listar_avaliacoes(request, cod_aluno):
    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)
    try:
        lista, ultima = servicos.avaliacoes_do_aluno(cod_aluno)
        request.session['avaliacoes'] = lista
        request.session['ultima_avaliacao'] = ultima
    except ErroDominio as erro:
        messages.error(request, erro.mensagem)
    return redirect('perfil', cod_aluno=cod_aluno)


def adicionar_treino(request):
    if not so_instrutor(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return JsonResponse({"message": "Método não permitido."}, status=405)
    try:
        dados = corpo_json_objeto(request)
    except ValueError:
        return JsonResponse(
            {"message": "Dados inválidos no corpo da requisição."},
            status=400)
    try:
        resultado = servicos.adicionar_treino(
            base.contexto_operacao(request), dados,
            request.session.get('cod_instrutor'),
            lambda cod_aluno: base.aluno_do_instrutor(request, cod_aluno))
    except ErroDominio as erro:
        return _erro_json(erro)
    return JsonResponse(resultado.dados)


def adicionar_exercicios_ao_treino(request):
    if not so_instrutor(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return JsonResponse({"message": "Método não permitido."}, status=405)
    try:
        dados = corpo_json_objeto(request)
    except ValueError:
        logger.exception("Erro ao processar JSON de exercicios")
        return JsonResponse({"message": "Erro ao processar JSON."}, status=400)
    try:
        resultado = servicos.adicionar_exercicios(
            base.contexto_operacao(request), dados,
            lambda cod_treino: base.treino_do_instrutor(
                request, cod_treino))
    except ErroDominio as erro:
        return _erro_json(erro)
    corpo = dict(resultado.dados)
    corpo["message"] = resultado.mensagem
    return JsonResponse(corpo)


def editar_exercicio(request, cod_exercicio):
    if not so_instrutor(request):
        return render(request, '403.html', status=403)
    if request.method != 'POST':
        return JsonResponse({"message": "Método não permitido."},
                            status=405)
    try:
        dados = corpo_json_objeto(request)
    except ValueError:
        return JsonResponse(
            {"message": "Dados inválidos no corpo da requisição."},
            status=400)
    try:
        resultado = servicos.editar_exercicio(
            base.contexto_operacao(request), cod_exercicio, dados,
            lambda cod_treino: base.treino_do_instrutor(
                request, cod_treino))
    except ErroDominio as erro:
        return _erro_json(erro)
    corpo = dict(resultado.dados)
    corpo["message"] = resultado.mensagem
    return JsonResponse(corpo)
