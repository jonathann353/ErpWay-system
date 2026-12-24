"""Telas de importacao e onboarding, visao HTTP fina (Fase 3).

Admin importa so para a academia dele; instrutor da
OK/sinaliza so aluno dele; aluno/instrutor completam so o
proprio cadastro. Dono da plataforma nao entra aqui: sem
impersonacao. A regra mora em ``servicos_importacao`` e
nos pacotes ``importacao``/``onboarding``.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from ..academia import importacao, onboarding
from ..core import base
from ..core.servicos import ErroDominio
from ...models_plataforma import Academia
from . import servicos_importacao


def _academia(request):
    academia = getattr(request, "academia_obj", None)
    if academia is not None:
        return academia
    academia_id = request.session.get("academia_id")
    if not academia_id:
        return None
    try:
        return Academia.objects.using(importacao.alias()).filter(
            pk=academia_id).first()
    except DatabaseError:
        return None


def _ator(request):
    try:
        return get_user_model().objects.using(
            importacao.alias()).filter(
                pk=request.session.get("user_id")).first()
    except DatabaseError:
        return None


def _403(request):
    return render(request, "403.html", status=403)


def importacao_view(request):
    if request.session.get("papel") != "admin":
        return _403(request)
    academia = _academia(request)
    contexto = servicos_importacao.contexto_importacao(academia)
    if "aviso" in contexto:
        return render(request, "plataforma/importacao.html", contexto)
    if request.method == "POST":
        try:
            resultado = servicos_importacao.acao_importacao(
                base.contexto_operacao(request), academia,
                request.POST.get("acao"), request.POST,
                request.FILES.get("planilha"), _ator(request))
        except ErroDominio as erro:
            messages.error(request, erro.mensagem)
        else:
            if resultado.dados.get("redirect"):
                messages.success(request, resultado.mensagem)
                for aviso in resultado.dados.get("avisos", []):
                    messages.warning(request, aviso)
                return redirect(resultado.dados["redirect"])
            contexto.update(resultado.dados)
            contexto = {**servicos_importacao.contexto_importacao(
                academia), **contexto}
    return render(request, "plataforma/importacao.html", contexto)


def modelo_planilha(request):
    if request.session.get("papel") != "admin":
        return _403(request)
    resposta = HttpResponse(
        importacao.modelo_csv(),
        content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = (
        'attachment; filename="modelo-importacao-erpway.csv"')
    return resposta


def conferencia_instrutor(request):
    if request.session.get("papel") != "instrutor":
        return _403(request)
    academia = _academia(request)
    cod_instrutor = request.session.get("cod_instrutor")
    contexto = servicos_importacao.contexto_conferencia(
        academia, cod_instrutor)
    if "aviso" in contexto:
        return render(request, "plataforma/conferencia.html", contexto)
    if request.method == "POST":
        try:
            resultado = servicos_importacao.acao_conferencia(
                base.contexto_operacao(request), academia,
                cod_instrutor, request.POST, _ator(request))
        except ErroDominio as erro:
            messages.error(request, erro.mensagem)
        else:
            if resultado.mensagem:
                messages.success(request, resultado.mensagem)
            return redirect("conferencia_instrutor")
    return render(request, "plataforma/conferencia.html", contexto)


def completar_cadastro(request):
    papel = request.session.get("papel")
    if papel not in ("aluno", "instrutor"):
        return _403(request)
    academia = _academia(request)
    codigo = request.session.get(
        "cod_aluno" if papel == "aluno" else "cod_instrutor")
    destino = ("perfil" if papel == "aluno"
               else "dashboard_instrutor")
    destino_kwargs = (
        {"cod_aluno": codigo} if papel == "aluno"
        else {"cod_instrutor": codigo})
    if academia is None or not codigo:
        messages.warning(
            request,
            "Completar cadastro e da academia vinculada; sua "
            "sessao atual segue normal.")
        return redirect(destino, **destino_kwargs)
    conferencia = onboarding.obter_ou_criar(academia, papel, codigo)
    if conferencia is None:
        messages.warning(
            request,
            "Conferencia aguardando a migration 0008; seu uso "
            "segue normal.")
        return redirect(destino, **destino_kwargs)
    url_destino = reverse(destino, kwargs=destino_kwargs)
    if request.method == "POST":
        try:
            resultado = servicos_importacao.completar_cadastro(
                base.contexto_operacao(request), academia, papel,
                codigo, request.POST, _ator(request))
        except ErroDominio as erro:
            # Erro mantem o modal aberto com o digitado.
            texto_erro = erro.mensagem.lower()
            campos_invalidos = []
            for trecho, campo in (
                    ("ciência", "ciencia_privacidade"),
                    ("ciencia", "ciencia_privacidade"),
                    ("confirme que leu", "ciencia_privacidade"),
                    ("politica de privacidade", "ciencia_privacidade"),
                    ("sobrenome", "sobrenome"),
                    ("cpf", "documento"),
                    ("nascimento", "data_nascimento"),
                    ("e-mail", "email")):
                if trecho in texto_erro and \
                        campo not in campos_invalidos:
                    campos_invalidos.append(campo)
            if not (request.POST.get("nome") or "").strip():
                campos_invalidos.append("nome")
            request.session["completar_cadastro_erro"] = {
                "erro": erro.mensagem,
                "campos_invalidos": campos_invalidos,
                "valores": {
                    campo: request.POST.get(campo, "")
                    for campo in (
                        "nome", "sobrenome", "documento",
                        "data_nascimento", "sexo", "num_confef",
                        "funcao", "telefone", "email")
                },
            }
            return redirect(url_destino + "?cadastro=aberto")
        nivel = resultado.dados.get("nivel", "success")
        getattr(messages, nivel)(request, resultado.mensagem)
        return redirect(url_destino)
    # Rota direta: tela da pessoa com o modal aberto.
    return redirect(url_destino + "?cadastro=aberto")
