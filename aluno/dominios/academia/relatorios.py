"""Academia: relatorios CSV/PDF, visao HTTP fina (Fase 3).

Dados e PDF vem de ``servicos_relatorios``; aqui ficam
autorizacao do papel, flag ja lida e a resposta.
"""

import csv

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render

from ..core import base
from ..core.base import pode_ver_aluno, so_admin
from ..core.servicos import ErroDominio
from . import servicos_relatorios
from .servicos_relatorios import (  # noqa: F401  (compatibilidade)
    _grafico_imc_png,
    _pdf_relatorio_aluno,
    _pdf_relatorio_instrutor,
)


def _contexto(request):
    return base.contexto_operacao(request, modulos={
        'relatorios_pdf': base._modulo_ativo(request, 'relatorios_pdf')})


def relatorio_csv(request):
    if not so_admin(request):
        return render(request, '403.html', status=403)
    try:
        linhas = servicos_relatorios.linhas_relatorio_csv(
            _contexto(request))
    except ErroDominio as erro:
        messages.error(request, erro.mensagem)
        return redirect('dashboard')
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = \
        'attachment; filename="relatorio-academia.csv"'
    writer = csv.writer(response, delimiter=';')
    for linha in linhas:
        writer.writerow(linha)
    return response


def gerar_relatorio_pdf(request, cod_aluno):
    if not (so_admin(request) or pode_ver_aluno(request, cod_aluno)):
        return render(request, '403.html', status=403)
    try:
        pdf_bytes = servicos_relatorios.pdf_relatorio_aluno(
            _contexto(request), cod_aluno)
    except ErroDominio as erro:
        if erro.status == 403 and not erro.mensagem:
            return render(request, '403.html', status=403)
        return HttpResponse(erro.mensagem, status=erro.status)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = \
        f'inline; filename="relatorio_aluno_{cod_aluno}.pdf"'
    return response


def gerar_relatorio_pdf_instrutor(request, cod_instrutor):
    """Admin gera o PDF do instrutor a partir da área dele."""
    if not so_admin(request):
        return render(request, '403.html', status=403)
    try:
        pdf_bytes = servicos_relatorios.pdf_relatorio_instrutor(
            _contexto(request), cod_instrutor)
    except ErroDominio as erro:
        if erro.status == 403 and not erro.mensagem:
            return render(request, '403.html', status=403)
        return HttpResponse(erro.mensagem, status=erro.status)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = (
        f'inline; filename="relatorio_instrutor_{cod_instrutor}.pdf"')
    return response
