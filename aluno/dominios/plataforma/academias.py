"""Plataforma: gestao das academias pelo dono, visao HTTP fina.

Cadastrar, editar, modulos, status, convite, implantacao e
revogacao de admin, sem entrar na conta da academia. A regra
mora em ``servicos.py`` (Fase 3); aqui fica gate, formulario
e traducao do resultado para modal/redirect.
"""

import csv

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from ...models_plataforma import Academia
from ..core.servicos import ErroDominio
from ..plataforma.forms_plataforma import AcademiaForm, ConfiguracaoForm
from . import base_dono, servicos
from .base_dono import (
    _academias_filtradas, _erros_do_formulario, _gate, _indisponivel,
    _ip, _voltar, _voltar_com_erro,
)


def _base_url(request):
    return request.build_absolute_uri('/').rstrip('/')


def _traduzir(request, resultado):
    nivel = resultado.dados.get('nivel', 'success')
    getattr(messages, nivel)(request, resultado.mensagem)
    return _voltar()


def _traduzir_erro(request, erro):
    if erro.status == 403 and not erro.mensagem:
        return render(request, "403.html", status=403)
    messages.error(request, erro.mensagem)
    return _voltar_com_erro(
        request, erro.dados.get('academia'), erro.dados.get('aba'))


def _gate_disponivel(request):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return None, recusa
    estado = base_dono._estado_plataforma()
    if estado != base_dono.schema.DISPONIVEL:
        return None, _indisponivel(request, estado)
    return usuario, None


@require_POST
def academia_revogar_admin(request, academia_id):
    """Revogacao manual do admin, na aba Responsavel e convite."""
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    return _traduzir(request, servicos.revogar_admin(
        usuario, _ip(request), academia_id))


@require_POST
def academia_criar(request):
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    form = AcademiaForm(request.POST)
    if not form.is_valid():
        messages.error(request, _erros_do_formulario(form))
        return _voltar_com_erro(request)
    try:
        resultado = servicos.criar_academia(
            usuario, _ip(request), _base_url(request),
            form.cleaned_data)
    except ErroDominio as erro:
        return _traduzir_erro(request, erro)
    return _traduzir(request, resultado)


@require_POST
def academia_editar(request, academia_id):
    """Salva dados e configuracao da academia (abas Dados/Config)."""
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    academia = get_object_or_404(Academia, pk=academia_id)
    form = AcademiaForm(request.POST, academia=academia)
    config_form = ConfiguracaoForm(request.POST)
    if not form.is_valid() or not config_form.is_valid():
        erros = "; ".join(filter(None, [
            _erros_do_formulario(form) if form.errors else "",
            _erros_do_formulario(config_form) if config_form.errors else "",
        ]))
        messages.error(request, erros)
        aba_erro = "configuracao" if config_form.errors \
            and not form.errors else "dados"
        return _voltar_com_erro(request, academia, aba_erro)
    try:
        resultado = servicos.editar_academia(
            usuario, _ip(request), _base_url(request), academia,
            form.cleaned_data, config_form.cleaned_data)
    except ErroDominio as erro:
        return _traduzir_erro(request, erro)
    return _traduzir(request, resultado)


@require_POST
def academia_modulo(request, academia_id, modulo):
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    try:
        resultado = servicos.alternar_modulo(
            usuario, _ip(request), academia_id, modulo,
            request.POST.get("ativo"))
    except ErroDominio as erro:
        return _traduzir_erro(request, erro)
    return _traduzir(request, resultado)


@require_POST
def academia_status(request, academia_id):
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    try:
        resultado = servicos.alterar_status(
            usuario, _ip(request), academia_id,
            request.POST.get("acao"), request.POST.get("motivo"))
    except ErroDominio as erro:
        return _traduzir_erro(request, erro)
    return _traduzir(request, resultado)


@require_POST
def academia_convite(request, academia_id, acao):
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    try:
        resultado = servicos.gerenciar_convite(
            usuario, _ip(request), _base_url(request), academia_id, acao)
    except ErroDominio as erro:
        return _traduzir_erro(request, erro)
    return _traduzir(request, resultado)


@require_POST
def academia_implantacao(request, academia_id, item):
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    try:
        resultado = servicos.alternar_implantacao(
            usuario, _ip(request), academia_id, item)
    except ErroDominio as erro:
        return _traduzir_erro(request, erro)
    return _traduzir(request, resultado)


@require_POST
def academias_csv(request):
    usuario, recusa = _gate_disponivel(request)
    if recusa is not None:
        return recusa
    _resumos, filtrados, filtros = _academias_filtradas(
        request, request.POST)
    linhas = servicos.linhas_csv(
        usuario, _ip(request), filtrados, filtros)
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = \
        'attachment; filename="erp-way-academias.csv"'
    resposta.write("\ufeff")
    escritor = csv.writer(resposta, delimiter=";")
    for linha in linhas:
        escritor.writerow(linha)
    return resposta


def academia_logo(request, academia_id):
    """Logo da academia no modal do dono: ver, enviar, remover.

    GET serve os bytes so para o dono autenticado (a sessao do
    dono nao abre rota da academia); POST grava/remove com
    auditoria. Antes da migration 0013, recusa honesta e nada
    e gravado. O dono nao ve foto de aluno/instrutor/admin.
    """
    from django.http import HttpResponse, HttpResponseNotFound
    from django.shortcuts import redirect
    from django.urls import reverse

    from ...models_plataforma import ImagemArmazenada
    from ..core import imagens
    from .base_dono import _auditar

    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    academia = get_object_or_404(Academia, pk=academia_id)
    if request.method == "GET":
        achado = imagens.logo_bytes(academia.pk)
        if not achado:
            return HttpResponseNotFound("Imagem nao encontrada.")
        dados, mime, hash_sha256 = achado
        resposta = HttpResponse(dados, content_type=mime)
        resposta["ETag"] = f'"{hash_sha256}"'
        resposta["Cache-Control"] = "private, max-age=3600"
        resposta["X-Content-Type-Options"] = "nosniff"
        return resposta
    if request.method != "POST":
        return HttpResponseNotFound("Imagem nao encontrada.")
    destino = (
        f"{reverse('dono_dashboard')}?abrir={academia.pk}&aba=dados")
    acao = request.POST.get("acao")
    try:
        if acao == "remover":
            if imagens.remover(
                    academia.pk, ImagemArmazenada.Tipo.LOGO, None):
                _auditar(_ip(request), usuario, "logo_removido",
                         academia, {})
                messages.success(
                    request,
                    f"Logo da academia {academia.nome} removido.")
            else:
                messages.info(
                    request, "Esta academia nao tinha logo.")
        elif acao == "enviar":
            processada = imagens.processar_logo(
                request.FILES.get("logo"))
            imagens.salvar(
                academia.pk, ImagemArmazenada.Tipo.LOGO, None,
                processada)
            _auditar(_ip(request), usuario, "logo_atualizado",
                     academia,
                     {"tamanho_bytes": processada["tamanho_bytes"],
                      "largura": processada["largura"],
                      "altura": processada["altura"]})
            messages.success(
                request,
                f"Logo da academia {academia.nome} atualizado.")
        else:
            messages.error(request, "Acao de logo nao reconhecida.")
    except imagens.ErroImagem as erro:
        messages.error(request, str(erro))
    return redirect(destino)


@require_POST
def academia_assinatura(request, academia_id, acao):
    """Assinatura SaaS no modal da academia (aba Assinatura).

    O dono salva plano/valores, gera cobrança e dá baixa manual
    com motivo, tudo auditado, sem entrar na academia.
    """
    from django.shortcuts import redirect
    from django.urls import reverse

    from . import cobranca_saas

    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    academia = get_object_or_404(Academia, pk=academia_id)
    destino = (
        f"{reverse('dono_dashboard')}?abrir={academia.pk}"
        "&aba=assinatura")
    try:
        if acao == "salvar":
            resultado = cobranca_saas.salvar_assinatura(
                academia, request.POST, usuario)
        elif acao in ("gerar_mensalidade", "gerar_implantacao"):
            tipo = ("mensalidade" if acao == "gerar_mensalidade"
                    else "implantacao")
            resultado = cobranca_saas.gerar_cobranca(
                academia, tipo, usuario)
        elif acao == "baixa_manual":
            resultado = cobranca_saas.baixa_manual(
                academia, request.POST.get("cobranca_id"), usuario,
                request.POST.get("motivo"))
        else:
            messages.error(request, "Ação de assinatura desconhecida.")
            return redirect(destino)
    except ErroDominio as erro:
        messages.error(request, erro.mensagem)
        return redirect(destino)
    messages.success(request, resultado.mensagem)
    return redirect(destino)
