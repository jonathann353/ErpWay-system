"""Confirmação de dispositivo / step-up (Pacote 7)."""

from urllib.parse import urlparse

from django.contrib import messages
from django.shortcuts import redirect, render

from ..contas import autenticacao
from . import dispositivos


def _destino(request):
    bruto = request.POST.get("next") or request.GET.get("next") or ""
    analisado = urlparse(bruto)
    if analisado.netloc or not analisado.path.startswith("/"):
        return "dono_dashboard" if request.session.get(
            "papel") == autenticacao.PAPEL_DONO_PLATAFORMA else "dashboard"
    return bruto


def confirmar_dispositivo(request):
    papel = request.session.get("papel")
    if papel not in dispositivos.PAPEIS or not request.session.get(
            "user_id"):
        return redirect("login")
    destino = _destino(request)
    dono = papel == autenticacao.PAPEL_DONO_PLATAFORMA
    if request.method != "POST":
        return render(request, "confirmar_dispositivo.html", {
            "dono": dono, "next": destino,
            "rotulo": dispositivos.sinais(request)["rotulo"]})
    username = request.session.get("username") or ""
    area = "step-up-dono" if dono else "step-up-academia"
    if autenticacao.login_bloqueado(request, username, area=area):
        return render(request, "confirmar_dispositivo.html", {
            "dono": dono, "next": destino,
            "error": autenticacao.LOGIN_BLOQUEIO}, status=429)
    confere = False
    if dono:
        from ..plataforma.base_dono import (
            _codigo_dois_fatores_confere, _dois_fatores_ativo)
        registro = _dois_fatores_ativo(request.session.get("user_id"))
        codigo = (request.POST.get("codigo") or "").strip()
        confere = bool(registro and codigo
                       and _codigo_dois_fatores_confere(registro, codigo))
    else:
        from django.contrib.auth import get_user_model
        conta = (get_user_model().objects.using(dispositivos.alias())
                 .filter(pk=request.session.get("user_id"),
                         username=username).first())
        usuario = ({"id": conta.pk, "username": conta.username,
                    "password": conta.password,
                    "is_active": conta.is_active}
                   if conta is not None else None)
        if usuario is None:
            try:
                usuario = autenticacao.buscar_usuario(username)
            except Exception:
                usuario = None
        senha = request.POST.get("senha") or ""
        confere = bool(
            usuario and str(usuario.get("id")) == str(
                request.session.get("user_id"))
            and autenticacao.conta_ativa(usuario)
            and autenticacao.senha_confere_e_migra(usuario, senha))
    if not confere:
        autenticacao.login_registrar_falha(request, username, area=area)
        return render(request, "confirmar_dispositivo.html", {
            "dono": dono, "next": destino,
            "error": "Confirmação inválida. Tente novamente."},
            status=403)
    autenticacao.login_limpar_falhas(request, username, area=area)
    resposta = redirect(destino)
    dispositivos.confirmar_step_up(request, resposta)
    messages.success(request, "Dispositivo confirmado com segurança.")
    return resposta
