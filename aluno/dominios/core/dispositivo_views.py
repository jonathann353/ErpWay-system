"""Confirmação de dispositivo / step-up (Pacote 7)."""

from urllib.parse import urlparse

from django.contrib import messages
from django.shortcuts import redirect, render

from ..contas import animacao, autenticacao
from . import dispositivos


def _destino(request):
    bruto = request.POST.get("next") or request.GET.get("next") or ""
    analisado = urlparse(bruto)
    if analisado.netloc or not analisado.path.startswith("/"):
        return "dono_dashboard" if request.session.get(
            "papel") == autenticacao.PAPEL_DONO_PLATAFORMA else "dashboard"
    return bruto


_SEM_ANIMACAO = (
    '/api/', '/meus-dados/exportar.', '/meus-dados/academia.',
    '/webhook/', '/logout/', '/dono/sair/', '/confirmar-dispositivo/',
    '/bem-vindo/', '/static/', '/favicon.ico')


def _destino_animavel(destino):
    """So pagina HTML interna entra na animacao pos-confirmacao.

    Download/exportacao/API e acao sensivel seguem direto: a
    animacao busca a tela atras dela e nao pode transformar um
    arquivo ou resposta de API em documento.
    """
    if not isinstance(destino, str) or not destino.startswith('/'):
        return False
    analisado = urlparse(destino)
    return not (
        analisado.scheme or analisado.netloc
        or analisado.path.startswith('//')
        or '\\' in analisado.path
        or analisado.path.startswith(_SEM_ANIMACAO)
        or analisado.path.endswith(('.pdf', '.csv', '.json', '.zip')))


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
    destino_url = destino
    if not destino_url.startswith('/'):
        # _destino devolve o nome da rota quando o next e invalido.
        from django.urls import reverse
        destino_url = reverse(destino_url)
    if papel in animacao.VARIANTES and _destino_animavel(destino_url):
        # Mesma logica do login: guarda o destino interno validado
        # e passa pela animacao do papel, que carrega a tela atras.
        request.session['animacao_destino'] = destino_url
        resposta = redirect('bem_vindo')
    else:
        resposta = redirect(destino)
    dispositivos.confirmar_step_up(request, resposta)
    messages.success(request, "Dispositivo confirmado com segurança.")
    return resposta
