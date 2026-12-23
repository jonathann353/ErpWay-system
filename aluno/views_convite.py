"""Aceite do convite de primeiro acesso (tela publica).

O responsavel pelo contrato abre o link do e-mail, cria username
e senha forte e entra como admin da propria academia, ja pronta.
O convite e de uso unico e o aceite e transacional: conta,
vinculo, consumo do convite e auditoria gravam juntos ou nada
grava. Token cru nunca aparece em log, auditoria ou tela do dono.

Estados recusados com erro claro e sem criar conta parcial:
link invalido, convite cancelado/expirado/ja utilizado, academia
suspensa/cancelada, username/e-mail duplicado, senha fraca ou
divergente e username reservado ao dono da plataforma.
"""

import hashlib
import logging
import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from . import autenticacao, convites
from .models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    ConviteAcademia,
    VinculoAcademia,
)

logger = logging.getLogger(__name__)

PAPEIS_ROTULOS = {
    "owner": "dono da academia",
    "admin": "administrador",
    "recepcao": "recepção",
    "instrutor": "instrutor",
    "aluno": "aluno",
}
_USERNAME_RE = re.compile(r"^[\w.@+-]+$")

# Validadores do Django falam ingles (LANGUAGE_CODE en-us); a tela
# do responsavel e pt-BR, entao traduz pelo codigo do erro.
_SENHA_ERROS_PT = {
    "password_too_short":
        "A senha é muito curta: use pelo menos 8 caracteres.",
    "password_too_common":
        "Esta senha é muito comum. Escolha outra.",
    "password_entirely_numeric":
        "A senha não pode ser só números.",
    "password_too_similar":
        "A senha é parecida demais com seus dados. Escolha outra.",
}


def _estado(convite):
    """(codigo, mensagem) do convite; codigo '' = pode aceitar."""
    if convite is None:
        return ("invalido",
                "Este link de convite não é válido. Confira o link "
                "do e-mail ou peça um novo convite ao dono da "
                "plataforma.")
    academia = convite.academia
    if convite.status == ConviteAcademia.Status.ACEITO:
        return ("aceito",
                "Este convite já foi utilizado. Se foi você, entre "
                "pelo login da academia com o usuário criado.")
    if convite.status == ConviteAcademia.Status.REVOGADO:
        return ("cancelado",
                "Este convite foi cancelado ou substituído por um "
                "novo. Use o link mais recente ou peça um novo "
                "convite ao dono da plataforma.")
    if convite.status == ConviteAcademia.Status.EXPIRADO \
            or convite.expira_em <= timezone.now():
        return ("expirado",
                "Este convite expirou. Peça ao dono da plataforma "
                "para reenviar o convite da academia.")
    if academia.status == Academia.Status.SUSPENSA:
        return ("suspensa",
                f"A academia {academia.nome} está suspensa no "
                "momento, então o primeiro acesso está pausado. "
                "Fale com o dono da plataforma.")
    if academia.status == Academia.Status.CANCELADA:
        return ("cancelada",
                f"O cadastro da academia {academia.nome} foi "
                "cancelado, então este convite não vale mais.")
    if not convites.vinculo_disponivel():
        return ("indisponivel",
                "O primeiro acesso ainda não foi liberado neste "
                "servidor. Tente de novo mais tarde ou fale com o "
                "dono da plataforma.")
    return "", ""


def _sugestao_username(email):
    base = re.sub(r"[^a-z0-9._-]", "", (email or "").split("@")[0].lower())
    return base[:30]


def _contexto(convite, codigo, mensagem, valores=None):
    academia = convite.academia if convite else None
    return {
        "convite": convite,
        "academia": academia,
        "papel_rotulo": PAPEIS_ROTULOS.get(
            convite.papel, convite.papel) if convite else "",
        "estado": codigo,
        "mensagem_estado": mensagem,
        "valores": valores or {},
        "username_sugerido": _sugestao_username(
            convite.email) if convite else "",
    }


def _chave_tentativas(request, token):
    ip = request.META.get("REMOTE_ADDR") or "sem-ip"
    bruto = f"convite|{hashlib.sha256(token.encode()).hexdigest()}|{ip}"
    return "convite-tentativas:" + hashlib.sha256(
        bruto.encode()).hexdigest()


def _tentativas_excedidas(request, token):
    limite = max(5, settings.LOGIN_MAX_TENTATIVAS * 2)
    return cache.get(_chave_tentativas(request, token), 0) >= limite


def _registrar_tentativa(request, token):
    chave = _chave_tentativas(request, token)
    try:
        cache.incr(chave)
    except ValueError:
        cache.set(chave, 1,
                  timeout=max(60, settings.LOGIN_JANELA_SEGUNDOS))


@never_cache
def convite_aceitar(request, token):
    try:
        convite = (ConviteAcademia.objects.select_related("academia")
                   .filter(token_hash=hashlib.sha256(
                       token.encode("utf-8")).hexdigest()).first())
    except DatabaseError:
        logger.warning("Aceite de convite sem banco da plataforma")
        return render(request, "plataforma/convite_aceitar.html",
                      _contexto(None, "indisponivel",
                                "O primeiro acesso está indisponível "
                                "agora. Tente de novo em alguns "
                                "minutos."),
                      status=503)

    codigo, mensagem = _estado(convite)
    if request.method != "POST":
        return render(request, "plataforma/convite_aceitar.html",
                      _contexto(convite, codigo, mensagem))

    if _tentativas_excedidas(request, token):
        return render(request, "plataforma/convite_aceitar.html",
                      _contexto(convite, "bloqueado",
                                "Muitas tentativas. Aguarde alguns "
                                "minutos e tente de novo."),
                      status=429)
    if codigo:
        return render(request, "plataforma/convite_aceitar.html",
                      _contexto(convite, codigo, mensagem))

    username = (request.POST.get("username") or "").strip()
    senha = request.POST.get("password1") or ""
    confirmacao = request.POST.get("password2") or ""
    valores = {"username": username}
    erros = []

    if not username or len(username) > 150 \
            or not _USERNAME_RE.match(username):
        erros.append(
            "Escolha um usuário válido: letras, números e . @ + - _")
    elif autenticacao.eh_dono_plataforma(username):
        erros.append("Este usuário não está disponível.")
    if senha != confirmacao:
        erros.append("As senhas não coincidem.")

    User = get_user_model()
    alias = convites.alias()
    if not erros:
        candidato = User(username=username, email=convite.email)
        try:
            validate_password(senha, user=candidato)
        except ValidationError as erro:
            for detalhe in erro.error_list:
                erros.append(_SENHA_ERROS_PT.get(
                    detalhe.code,
                    "A senha não atende às regras de segurança."))

    if erros:
        _registrar_tentativa(request, token)
        contexto = _contexto(convite, "", "", valores)
        contexto["erros"] = erros
        return render(request, "plataforma/convite_aceitar.html",
                      contexto)

    academia = convite.academia
    nome = (academia.nome_responsavel or "").strip()
    primeiro, _, resto = nome.partition(" ")
    try:
        with transaction.atomic(using=alias):
            # Trava a linha: dois cliques simultaneos nao criam
            # duas contas nem consomem o convite duas vezes.
            travado = (ConviteAcademia.objects.using(alias)
                       .select_for_update().select_related("academia")
                       .get(pk=convite.pk))
            codigo, mensagem = _estado(travado)
            if codigo:
                raise _AceiteRecusado(codigo, mensagem)
            if User.objects.using(alias).filter(
                    username__iexact=username).exists():
                raise _AceiteRecusado(
                    "", "Este usuário já existe. Escolha outro.")
            if User.objects.using(alias).filter(
                    email__iexact=convite.email).exists():
                raise _AceiteRecusado(
                    "", "Já existe uma conta com este e-mail. "
                        "Entre pelo login da academia ou peça ajuda "
                        "ao dono da plataforma.")
            usuario = User.objects.db_manager(alias).create_user(
                username=username, email=convite.email,
                password=senha, first_name=primeiro[:150],
                last_name=resto[:150], is_superuser=False,
                is_staff=False, is_active=True)
            VinculoAcademia.objects.using(alias).create(
                academia=travado.academia, usuario=usuario,
                papel=travado.papel, ativo=True)
            travado.aceitar(usuario)
            AuditoriaPlataforma.registrar(
                "convite_aceito", academia=travado.academia,
                ator=usuario, entidade="academia",
                entidade_id=travado.academia.pk,
                detalhes={"email": convite.email,
                          "papel": travado.papel},
                ator_rotulo=username)
            convite = travado
            academia = travado.academia
            usuario_id = usuario.pk
    except _AceiteRecusado as recusa:
        _registrar_tentativa(request, token)
        contexto = _contexto(convite, recusa.codigo, recusa.mensagem,
                             valores)
        if not recusa.codigo:
            contexto["erros"] = [recusa.mensagem]
            contexto["mensagem_estado"] = ""
        return render(request, "plataforma/convite_aceitar.html",
                      contexto)
    except IntegrityError:
        _registrar_tentativa(request, token)
        contexto = _contexto(convite, "", "", valores)
        contexto["erros"] = [
            "Este usuário já existe ou o convite acabou de ser "
            "utilizado. Confira e tente de novo."]
        return render(request, "plataforma/convite_aceitar.html",
                      contexto)

    cache.delete(_chave_tentativas(request, token))
    # Primeiro acesso completo: entra direto como admin da academia.
    request.session.flush()
    request.session["username"] = username
    request.session["user_id"] = usuario_id
    request.session["papel"] = convite.papel
    request.session["academia_id"] = academia.pk
    request.session["academia_nome"] = academia.nome
    messages.success(
        request,
        f"Bem-vindo(a) à {academia.nome}. Sua conta de "
        f"{PAPEIS_ROTULOS.get(convite.papel, convite.papel)} está "
        "pronta.")
    if convite.papel == "admin":
        return redirect("dashboard")
    return redirect("login")


class _AceiteRecusado(Exception):
    def __init__(self, codigo, mensagem):
        super().__init__(mensagem)
        self.codigo = codigo
        self.mensagem = mensagem
