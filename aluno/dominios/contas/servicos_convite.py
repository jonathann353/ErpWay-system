"""Servico de aceite de convite (sem request/template).

O responsavel pelo contrato abre o link do e-mail, cria username
e senha forte e entra como admin da propria academia, ja pronta.
O convite e de uso unico e o aceite e transacional: conta,
vinculo, consumo do convite e auditoria gravam juntos ou nada
grava. Token cru nunca aparece em log, auditoria ou tela do dono.

Estados recusados com erro claro e sem criar conta parcial:
link invalido, convite cancelado/expirado/ja utilizado, academia
suspensa/cancelada, username/e-mail duplicado, senha fraca ou
divergente e username reservado ao dono da plataforma.

O mesmo desenho vale para aluno/instrutor (B02, rota
``/convite/primeiro-acesso/<token>/``): o aceite cria a conta e
vincula ``ID_auth`` somente ao registro do convite. Conta ja
existente com o e-mail nunca e vinculada por aqui.
"""

import hashlib
import logging
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone

from ..core import imagens, lgpd
from ..core.leituras_orm import (
    coluna_sobrenome_instrutor_existe, coluna_tenant_existe,
    marcar_sobrenome_instrutor_ausente)
from ..core import servicos_notificacoes
from ..core.servicos import Resultado
from ..contas import autenticacao

from ..contas import convites
from ...models_espelho import AlunoEspelho, InstrutorEspelho
from ...models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    ConviteAcademia,
    ConvitePrimeiroAcesso,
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


def _logo_do_convite(convite, codigo):
    """Logo so com convite valido: token invalido nao revela."""
    if convite is None or codigo:
        return False
    academia_id = getattr(convite, "academia_id", None)
    if not academia_id:
        return False
    return imagens.metadado(
        academia_id, imagens.ImagemArmazenada.Tipo.LOGO,
        None) is not None


def _contexto(convite, codigo, mensagem, valores=None):
    academia = convite.academia if convite else None
    return {
        "academia_logo_presente": _logo_do_convite(convite, codigo),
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


def _chave_tentativas(ip, token):
    ip = ip or "sem-ip"
    bruto = f"convite|{hashlib.sha256(token.encode()).hexdigest()}|{ip}"
    return "convite-tentativas:" + hashlib.sha256(
        bruto.encode()).hexdigest()


def _tentativas_excedidas(ip, token):
    limite = max(5, settings.LOGIN_MAX_TENTATIVAS * 2)
    return cache.get(_chave_tentativas(ip, token), 0) >= limite


def _registrar_tentativa(ip, token):
    chave = _chave_tentativas(ip, token)
    try:
        cache.incr(chave)
    except ValueError:
        cache.set(chave, 1,
                  timeout=max(60, settings.LOGIN_JANELA_SEGUNDOS))


def aceitar_convite_responsavel(token, dados_post, ip):
    try:
        convite = (ConviteAcademia.objects.select_related("academia")
                   .filter(token_hash=hashlib.sha256(
                       token.encode("utf-8")).hexdigest()).first())
    except DatabaseError:
        logger.warning("Aceite de convite sem banco da plataforma")
        return Resultado(dados={"contexto": _contexto(None, "indisponivel",
                                "O primeiro acesso está indisponível "
                                "agora. Tente de novo em alguns "
                                "minutos."), "status": 503})

    codigo, mensagem = _estado(convite)
    if dados_post is None:
        return Resultado(dados={"contexto": _contexto(convite, codigo, mensagem)})

    if _tentativas_excedidas(ip, token):
        return Resultado(dados={"contexto": _contexto(convite, "bloqueado",
                                "Muitas tentativas. Aguarde alguns "
                                "minutos e tente de novo."), "status": 429})
    if codigo:
        return Resultado(dados={"contexto": _contexto(convite, codigo, mensagem)})

    username = (dados_post.get("username") or "").strip()
    senha = dados_post.get("password1") or ""
    confirmacao = dados_post.get("password2") or ""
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
    # Fase 6: ciencia de privacidade/termos obrigatoria e
    # registrada; sem a tabela da 0009, avisa sem fingir.
    if not lgpd.ciencia_marcada(dados_post):
        erros.append(lgpd.MENSAGEM_CIENCIA)
    elif not lgpd.tabelas_disponiveis():
        erros.append(lgpd.MENSAGEM_AGUARDA_0009)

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
        _registrar_tentativa(ip, token)
        contexto = _contexto(convite, "", "", valores)
        contexto["erros"] = erros
        return Resultado(dados={"contexto": contexto})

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
            lgpd.registrar_consentimento(
                usuario,
                lgpd.ConsentimentoTitular.Origem
                .CONVITE_RESPONSAVEL,
                academia_id=travado.academia_id,
                papel=travado.papel, usando=alias)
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
        _registrar_tentativa(ip, token)
        contexto = _contexto(convite, recusa.codigo, recusa.mensagem,
                             valores)
        if not recusa.codigo:
            contexto["erros"] = [recusa.mensagem]
            contexto["mensagem_estado"] = ""
        return Resultado(dados={"contexto": contexto})
    except IntegrityError:
        _registrar_tentativa(ip, token)
        contexto = _contexto(convite, "", "", valores)
        contexto["erros"] = [
            "Este usuário já existe ou o convite acabou de ser "
            "utilizado. Confira e tente de novo."]
        return Resultado(dados={"contexto": contexto})

    cache.delete(_chave_tentativas(ip, token))
    # Primeiro acesso completo: entra direto como admin da academia.
    sessao = {"username": username, "user_id": usuario_id,
              "papel": convite.papel, "academia_id": academia.pk,
              "academia_nome": academia.nome}
    return Resultado(
        mensagem=(f"Bem-vindo(a) à {academia.nome}. Sua conta de "
                  f"{PAPEIS_ROTULOS.get(convite.papel, convite.papel)} "
                  "está pronta."),
        dados={"sessao": sessao,
               "destino": "dashboard" if convite.papel == "admin"
               else "login", "args": ()})


class _AceiteRecusado(Exception):
    def __init__(self, codigo, mensagem):
        super().__init__(mensagem)
        self.codigo = codigo
        self.mensagem = mensagem


# --- Primeiro acesso de aluno/instrutor (B02) ----------------------

def _status_ativo(valor):
    if isinstance(valor, bool):
        return valor
    texto = str(valor or "").strip().lower()
    if texto in ("true", "t", "1", "ativo", "ativa", "sim", "s", "on"):
        return True
    if texto in ("false", "f", "0", "inativo", "inativa", "nao",
                 "não", "n", "off"):
        return False
    return None


def _registro_primeiro_acesso(convite, alias, travar=False):
    """Linha de dominio do convite, ou None."""
    if convite.papel == "aluno":
        consulta = AlunoEspelho.objects.using(alias).filter(
            cod_aluno=convite.cod_registro)
    else:
        consulta = InstrutorEspelho.objects.using(alias).filter(
            cod_instrutor=convite.cod_registro)
    if not coluna_tenant_existe():
        # Pre-0006: nao selecionar colunas que ainda nao existem.
        consulta = consulta.defer(
            "academia_id", "codigo_origem", "lote_importacao_id")
    if convite.papel == "instrutor" and not \
            coluna_sobrenome_instrutor_existe():
        consulta = consulta.defer("sobrenome")
    if travar:
        consulta = consulta.select_for_update()
    registro = consulta.first()
    if convite.papel == "instrutor":
        marcar_sobrenome_instrutor_ausente(registro)
    return registro


def _estado_primeiro_acesso(convite, alias=None):
    """(codigo, mensagem); codigo '' = pode aceitar."""
    if convite is None:
        return ("invalido",
                "Este link de convite não é válido. Confira o link "
                "do e-mail ou peça um novo convite à administração "
                "da academia.")
    if convite.status == ConvitePrimeiroAcesso.Status.ACEITO:
        return ("aceito",
                "Este convite já foi utilizado. Se foi você, entre "
                "pelo login da academia com o usuário criado.")
    if convite.status == ConvitePrimeiroAcesso.Status.REVOGADO:
        return ("cancelado",
                "Este convite foi cancelado ou substituído por um "
                "novo. Use o link mais recente ou peça um novo "
                "convite à administração da academia.")
    if convite.status == ConvitePrimeiroAcesso.Status.EXPIRADO \
            or convite.expira_em <= timezone.now():
        return ("expirado",
                "Este convite expirou. Peça à administração da "
                "academia para reenviar o convite.")
    if not convites.primeiro_acesso_disponivel():
        return ("indisponivel",
                "O primeiro acesso ainda não foi liberado neste "
                "servidor. Tente de novo mais tarde ou fale com a "
                "administração da academia.")
    alias = alias or convites.alias()
    try:
        registro = _registro_primeiro_acesso(convite, alias)
    except DatabaseError:
        return ("indisponivel",
                "O primeiro acesso está indisponível agora. Tente "
                "de novo em alguns minutos.")
    rotulo = PAPEIS_ROTULOS.get(convite.papel, convite.papel)
    if registro is None:
        return ("invalido",
                f"O cadastro de {rotulo} deste convite não existe "
                "mais. Peça um novo convite à administração da "
                "academia.")
    if _status_ativo(registro.status) is False:
        return ("inativo",
                f"Seu cadastro de {rotulo} está inativo no momento, "
                "então o primeiro acesso está pausado. Fale com a "
                "administração da academia.")
    id_auth = (registro.id_auth if convite.papel == "aluno"
               else registro.id_auth_id)
    if id_auth:
        return ("ja_vinculado",
                f"Este cadastro de {rotulo} já tem login vinculado. "
                "Entre pelo login da academia ou peça ajuda à "
                "administração.")
    if getattr(registro, "academia_id", None) != convite.academia_id:
        return ("invalido",
                "Este convite não corresponde mais ao cadastro. "
                "Peça um novo convite à administração da academia.")
    if convite.academia_id and convite.academia is not None \
            and not convite.academia.operante:
        return ("suspensa",
                "A academia deste convite está suspensa ou "
                "cancelada no momento. Fale com a administração.")
    if (registro.email or "").strip().lower() != convite.email:
        return ("email_trocado",
                "O e-mail do cadastro mudou depois que este convite "
                "foi emitido, então ele não vale mais. Peça um novo "
                "convite à administração da academia.")
    return "", ""


def _contexto_primeiro_acesso(convite, codigo, mensagem,
                              valores=None):
    return {
        "academia_logo_presente": _logo_do_convite(convite, codigo),
        "convite": convite,
        "academia": None,
        "nome_convidado": convite.nome if convite else "",
        "papel_rotulo": PAPEIS_ROTULOS.get(
            convite.papel, convite.papel) if convite else "",
        "estado": codigo,
        "mensagem_estado": mensagem,
        "valores": valores or {},
        "username_sugerido": _sugestao_username(
            convite.email) if convite else "",
        "primeiro_acesso": True,
    }


def aceitar_convite_primeiro_acesso(token, dados_post, ip):
    alias = convites.alias()
    try:
        convite = (ConvitePrimeiroAcesso.objects.using(alias)
                   .filter(token_hash=hashlib.sha256(
                       token.encode("utf-8")).hexdigest()).first())
    except DatabaseError:
        logger.warning("Aceite de primeiro acesso sem banco")
        return Resultado(dados={"contexto": _contexto_primeiro_acesso(
                None, "indisponivel",
                "O primeiro acesso está indisponível agora. Tente "
                "de novo em alguns minutos."), "status": 503})

    codigo, mensagem = _estado_primeiro_acesso(convite, alias)
    if dados_post is None:
        return Resultado(dados={"contexto": _contexto_primeiro_acesso(
                          convite, codigo, mensagem)})
    if _tentativas_excedidas(ip, token):
        return Resultado(dados={"contexto": _contexto_primeiro_acesso(
                          convite, "bloqueado",
                          "Muitas tentativas. Aguarde alguns "
                          "minutos e tente de novo."), "status": 429})
    if codigo:
        return Resultado(dados={"contexto": _contexto_primeiro_acesso(
                          convite, codigo, mensagem)})

    username = (dados_post.get("username") or "").strip()
    senha = dados_post.get("password1") or ""
    confirmacao = dados_post.get("password2") or ""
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
    # Fase 6: ciencia de privacidade/termos obrigatoria e
    # registrada; sem a tabela da 0009, avisa sem fingir.
    if not lgpd.ciencia_marcada(dados_post):
        erros.append(lgpd.MENSAGEM_CIENCIA)
    elif not lgpd.tabelas_disponiveis():
        erros.append(lgpd.MENSAGEM_AGUARDA_0009)

    User = get_user_model()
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
        _registrar_tentativa(ip, token)
        contexto = _contexto_primeiro_acesso(convite, "", "", valores)
        contexto["erros"] = erros
        return Resultado(dados={"contexto": contexto})

    nome = (convite.nome or "").strip()
    primeiro, _, resto = nome.partition(" ")
    try:
        with transaction.atomic(using=alias):
            # Trava convite e registro: dois cliques simultaneos
            # nao criam duas contas nem vinculam duas vezes.
            travado = (ConvitePrimeiroAcesso.objects.using(alias)
                       .select_for_update().get(pk=convite.pk))
            codigo, mensagem = _estado_primeiro_acesso(travado, alias)
            if codigo:
                raise _AceiteRecusado(codigo, mensagem)
            registro = _registro_primeiro_acesso(
                travado, alias, travar=True)
            if registro is None:
                raise _AceiteRecusado(
                    "invalido",
                    "O cadastro deste convite não existe mais. "
                    "Peça um novo convite à administração.")
            if User.objects.using(alias).filter(
                    username__iexact=username).exists():
                raise _AceiteRecusado(
                    "", "Este usuário já existe. Escolha outro.")
            if User.objects.using(alias).filter(
                    email__iexact=travado.email).exists():
                # B02: conta existente nunca e vinculada pelo
                # convite nem pelo e-mail.
                raise _AceiteRecusado(
                    "", "Já existe uma conta com este e-mail. "
                        "Entre pelo login da academia ou peça ajuda "
                        "à administração.")
            usuario = User.objects.db_manager(alias).create_user(
                username=username, email=travado.email,
                password=senha, first_name=primeiro[:150],
                last_name=resto[:150], is_superuser=False,
                is_staff=False, is_active=True)
            if travado.papel == "aluno":
                atualizados = (
                    AlunoEspelho.objects.using(alias)
                    .filter(cod_aluno=travado.cod_registro,
                            id_auth__isnull=True)
                    .update(id_auth=usuario.pk))
            else:
                atualizados = (
                    InstrutorEspelho.objects.using(alias)
                    .filter(cod_instrutor=travado.cod_registro,
                            id_auth__isnull=True)
                    .update(id_auth_id=usuario.pk))
            if atualizados != 1:
                raise _AceiteRecusado(
                    "ja_vinculado",
                    "Este cadastro já tem login vinculado. Entre "
                    "pelo login da academia ou peça ajuda à "
                    "administração.")
            travado.aceitar(usuario)
            lgpd.registrar_consentimento(
                usuario,
                lgpd.ConsentimentoTitular.Origem
                .CONVITE_PRIMEIRO_ACESSO,
                academia_id=travado.academia_id,
                papel=travado.papel,
                cod_registro=travado.cod_registro,
                usando=alias)
            AuditoriaPlataforma.registrar(
                "convite_primeiro_acesso_aceito",
                academia_id=travado.academia_id,
                ator=usuario, entidade=travado.papel,
                entidade_id=travado.cod_registro,
                detalhes={"email": travado.email,
                          "papel": travado.papel},
                ator_rotulo=username)
            convite = travado
            usuario_id = usuario.pk
    except _AceiteRecusado as recusa:
        _registrar_tentativa(ip, token)
        contexto = _contexto_primeiro_acesso(
            convite, recusa.codigo, recusa.mensagem, valores)
        if not recusa.codigo:
            contexto["erros"] = [recusa.mensagem]
            contexto["mensagem_estado"] = ""
        return Resultado(dados={"contexto": contexto})
    except IntegrityError:
        _registrar_tentativa(ip, token)
        contexto = _contexto_primeiro_acesso(convite, "", "", valores)
        contexto["erros"] = [
            "Este usuário já existe ou o convite acabou de ser "
            "utilizado. Confira e tente de novo."]
        return Resultado(dados={"contexto": contexto})

    cache.delete(_chave_tentativas(ip, token))
    # Quem precisa saber do primeiro acesso: administracao e,
    # se aluno, o instrutor dele. O proprio nao recebe.
    try:
        registro = _registro_primeiro_acesso(convite, alias)
        destinatarios = [('admin', None)]
        if convite.papel == 'aluno' and registro is not None:
            destinatarios.append(
                ('instrutor', registro.cod_instrutor_id))
        nome_aceite = (convite.nome or username).strip()
        servicos_notificacoes.gravar_direto(
            convite.academia,
            (convite.papel, convite.cod_registro, nome_aceite),
            destinatarios, 'convite_aceito',
            'Primeiro acesso concluído',
            f'{nome_aceite} aceitou o convite e criou o acesso '
            f'de {PAPEIS_ROTULOS.get(convite.papel, convite.papel)}. '
            'Acompanhe o completar cadastro na conferência.',
            convite.papel, convite.cod_registro)
    except Exception:
        logger.exception('Falha ao notificar aceite de convite')
    sessao = {"username": username, "user_id": usuario_id,
              "papel": convite.papel}
    if convite.academia_id:
        sessao["academia_id"] = convite.academia_id
        if convite.academia is not None:
            sessao["academia_nome"] = convite.academia.nome
    if convite.papel == "aluno":
        sessao["cod_aluno"] = convite.cod_registro
    else:
        sessao["cod_instrutor"] = convite.cod_registro
    return Resultado(
        mensagem=(f"Bem-vindo(a). Sua conta de "
                  f"{PAPEIS_ROTULOS.get(convite.papel, convite.papel)} "
                  "está pronta."),
        dados={"sessao": sessao,
               "destino": "perfil" if convite.papel == "aluno"
               else "dashboard_instrutor",
               "args": (convite.cod_registro,)})
