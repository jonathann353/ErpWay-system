"""Area do dono da plataforma (Fase 1).

Tela exclusiva de quem e dono do sistema: cadastra e edita
academias, ativa modulos, gerencia convite do responsável pelo
contrato, muda status e ve a auditoria -- tudo daqui, sem entrar
na conta de nenhuma academia (sem impersonacao).

Acesso: papel proprio ``dono_plataforma``, separado do admin da
academia, com login proprio em ``/dono/login/`` e allowlist de
usernames no ambiente (``ERP_PLATFORM_OWNER_USERNAMES``).
``is_superuser``/``is_staff`` nao concedem o papel: admin de
academia, aluno e instrutor recebem 403, e sessao de academia
nunca satisfaz a guarda daqui (nem a do dono abre a academia).

As tabelas da plataforma nascem nas migrations 0002/0003/0004.
Sem alias ``erp`` ou sem as tabelas base, a tela abre com aviso
honesto e nenhuma acao grava -- sem 500 e sem dado de
demonstracao. O convite e enviado por e-mail (link de uso unico,
so o hash no banco) quando SMTP esta configurado e a tabela de
vinculo da 0004 ja existe; senao fica envio pendente com o
motivo. O aceite cria a conta admin vinculada a academia.
2FA TOTP da conta do dono (B07): ativacao na area do dono,
login em duas etapas quando ativo, recuperacao de uso unico.
"""

import csv
import ipaddress
import logging
import math
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import DatabaseError, IntegrityError, connections, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import autenticacao, convites, dois_fatores, plataforma
from .forms_plataforma import (
    MODULOS_PAGAMENTO,
    PLANOS_SAAS,
    AcademiaForm,
    ConfiguracaoForm,
    configuracao_inicial,
    modulos_pagamento_efetivos,
)
from .models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    ConfiguracaoAcademia,
    ConviteAcademia,
    DoisFatoresDono,
    ModuloAcademia,
    VinculoAcademia,
)

logger = logging.getLogger(__name__)

TRIAL_DIAS = 14
CONVITE_DIAS = 7
TABELAS_PLATAFORMA = {
    "plataforma_academia",
    "plataforma_configuracao_academia",
    "plataforma_modulo_academia",
    "plataforma_convite_academia",
    "plataforma_auditoria",
}
STATUS_ROTULOS = dict(Academia.Status.choices)
CATEGORIAS_AUDITORIA = {
    "cadastro": ("academia_criada",),
    "edicao": ("academia_editada", "responsavel_trocado",
               "admin_revogado"),
    "convite": ("convite_criado", "convite_reemitido",
                "convite_cancelado", "convite_enviado",
                "convite_envio_falhou", "convite_aceito"),
    "modulo": ("modulo_ativado", "modulo_desativado"),
    "configuracao": ("configuracao_atualizada",),
    "status": ("status_alterado",),
    "implantacao": ("implantacao_atualizada",),
    "exportacao": ("exportacao_csv",),
}
ACOES_ROTULOS = {
    "academia_criada": "cadastrou a academia",
    "academia_editada": "editou os dados da academia",
    "responsavel_trocado": "trocou o responsável e gerou novo convite",
    "admin_revogado": "revogou o acesso do admin da academia",
    "convite_criado": "criou o convite do responsável",
    "convite_reemitido": "reemitiu o convite do responsável",
    "convite_cancelado": "cancelou o convite do responsável",
    "convite_enviado": "enviou o convite por e-mail",
    "convite_envio_falhou": "não conseguiu enviar o convite por e-mail",
    "convite_aceito": "aceitou o convite e assumiu a academia",
    "configuracao_atualizada": "atualizou a configuração",
    "modulo_ativado": "ativou um módulo",
    "modulo_desativado": "desativou um módulo",
    "status_alterado": "alterou o status",
    "implantacao_atualizada": "atualizou a implantação",
    "exportacao_csv": "exportou a lista de academias em CSV",
}


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def _plataforma_disponivel():
    """True somente com as 5 tabelas da plataforma no alias certo."""
    try:
        with connections[_alias()].cursor() as cursor:
            tabelas = set(connections[_alias()].introspection
                          .table_names(cursor))
    except DatabaseError:
        return False
    return TABELAS_PLATAFORMA.issubset(tabelas)


def _usuario_dono(request):
    """Usuario da sessao se for dono da plataforma, senao None.

    Exige papel dono_plataforma na sessao E username na allowlist
    do ambiente, conferidos a cada pedido. Com o banco acessivel,
    a conta precisa existir e estar ativa; superusuario nao basta
    nem e necessario. Sem banco acessivel (alias nao configurado),
    vale a sessao que o login do dono estabeleceu apos conferir
    senha e allowlist -- mas a allowlist continua sendo conferida.
    """
    if request.session.get("papel") != autenticacao.PAPEL_DONO_PLATAFORMA:
        return None
    username = request.session.get("username")
    user_id = request.session.get("user_id")
    if not username or not user_id:
        return None
    if not autenticacao.eh_dono_plataforma(username):
        return None
    try:
        usuario = (get_user_model().objects.using(_alias())
                   .filter(pk=user_id).first())
    except (DatabaseError, ValueError, TypeError):
        return _usuario_da_sessao(request)
    if usuario is None:
        if "erp" in settings.DATABASES:
            return None
        return _usuario_da_sessao(request)
    if usuario.is_active and autenticacao.eh_dono_plataforma(
            usuario.username):
        return usuario
    return None


class _UsuarioSessao:
    """Identidade minima para auditoria quando o banco nao responde."""

    def __init__(self, request):
        self.pk = None
        self.id = None
        self.username = request.session.get("username") or "dono"


def _usuario_da_sessao(request):
    return _UsuarioSessao(request)


def _ator_fk(usuario):
    return usuario if getattr(usuario, "pk", None) else None


def _ip(request):
    bruto = request.META.get("REMOTE_ADDR") or ""
    try:
        return str(ipaddress.ip_address(bruto))
    except ValueError:
        return None


def _auditar(request, usuario, acao, academia=None, detalhes=None):
    AuditoriaPlataforma.registrar(
        acao, academia=academia, ator=_ator_fk(usuario),
        entidade="academia" if academia else "",
        entidade_id=academia.pk if academia else "",
        detalhes=detalhes or {}, ip=_ip(request),
        ator_rotulo=usuario.username)


def _gate(request):
    """(usuario, resposta_de_recusa) -- um dos dois vem preenchido."""
    usuario = _usuario_dono(request)
    if usuario is None:
        return None, render(request, "403.html", status=403)
    return usuario, None


def _indisponivel(request):
    messages.error(
        request,
        "As tabelas da plataforma ainda não foram aplicadas no banco. "
        "Nada foi gravado.")
    return redirect("dono_dashboard")


def _voltar():
    """Sucesso fecha o modal e volta para a lista atualizada."""
    return redirect("dono_dashboard")


CAMPOS_FORMULARIO_DONO = (
    "nome", "slug", "documento", "nome_responsavel",
    "email_responsavel", "telefone", "plano_saas",
    "vencimento", "vencimento_dia_fixo", "assinaturas", "cobranca",
    "cadastro", "matricula_cobrada", "tolerancia_atraso_dias",
    "bloqueio_acesso_dias", "acao", "motivo",
)


def _voltar_com_erro(request, academia=None, aba=None):
    """Erro reabre somente o modal/aba e preserva o que foi digitado."""
    valores = {
        campo: (request.POST.get(campo) or "")[:500]
        for campo in CAMPOS_FORMULARIO_DONO
        if campo in request.POST
    }
    request.session["dono_formulario_erro"] = {
        "academia_id": academia.pk if academia is not None else None,
        "aba": aba or "dados",
        "valores": valores,
    }
    destino = reverse("dono_dashboard")
    if academia is None:
        return redirect(f"{destino}?novo=1")
    return redirect(
        f"{destino}?abrir={academia.pk}&aba={aba or 'dados'}")


def _erros_do_formulario(form):
    return "; ".join(
        f"{campo}: {', '.join(erros)}"
        for campo, erros in form.errors.items())


def _convite_atual(academia):
    convites = list(academia.convites.all())
    return convites[0] if convites else None


def _convite_estado(convite, agora):
    if convite is None:
        return "sem_convite", "Sem convite"
    if convite.status == ConviteAcademia.Status.PENDENTE:
        if convite.expira_em <= agora:
            return "expirado", "Expirado"
        return "pendente", "Pendente"
    if convite.status == ConviteAcademia.Status.ACEITO:
        return "aceito", "Aceito"
    if convite.status == ConviteAcademia.Status.REVOGADO:
        return "cancelado", "Cancelado"
    return "expirado", "Expirado"


def _motivo_envio(convite, estado, motivo_codigo):
    """Rotulo honesto do envio pendente, ou '' se ja saiu/aceitou."""
    if convite is None or estado != "pendente" or convite.enviado_em:
        return ""
    if motivo_codigo:
        return convites.MOTIVOS_ROTULOS.get(
            motivo_codigo, "envio pendente")
    return convites.MOTIVOS_ROTULOS[convites.MOTIVO_FALHA_ENVIO]


def _checklist(academia, modulos, convite, agora, motivo_envio=""):
    estado, _ = _convite_estado(convite, agora)
    aceitou = any(c.status == ConviteAcademia.Status.ACEITO
                  for c in academia.convites.all())
    enviado = bool(convite and (convite.enviado_em or aceitou))
    itens = [
        {"chave": "dados", "rotulo": "Dados conferidos",
         "dica": "Nome, slug, documento e responsável revisados.",
         "feito": academia.implantacao_dados_conferidos,
         "manual": True},
        {"chave": "modulos", "rotulo": "Modulos definidos",
         "dica": "Ao menos um método de pagamento ativo.",
         "feito": any(m["ativo"] for m in modulos),
         "manual": False, "aba": "modulos"},
        {"chave": "convite_enviado", "rotulo": "Convite enviado",
         "dica": ("E-mail com o link de primeiro acesso."
                  if enviado else
                  (motivo_envio or "Convite criado; envio pendente.")
                  .capitalize() + "."),
         "feito": enviado, "manual": False, "aba": "convite"},
        {"chave": "responsavel_aceitou",
         "rotulo": "Responsavel aceitou e assumiu",
         "dica": "O responsável entra e administra a própria academia.",
         "feito": aceitou, "manual": False, "aba": "convite"},
        {"chave": "config", "rotulo": "Configuracao revisada",
         "dica": "Vencimento, assinaturas, cobrança e cadastro.",
         "feito": academia.implantacao_config_revisada,
         "manual": True},
    ]
    feitos = sum(1 for item in itens if item["feito"])
    return itens, feitos


def _resumo_academia(academia, agora, motivo_codigo=""):
    modulos = modulos_pagamento_efetivos(academia)
    convite = _convite_atual(academia)
    estado_convite, rotulo_convite = _convite_estado(convite, agora)
    motivo_envio = _motivo_envio(convite, estado_convite, motivo_codigo)
    checklist, feitos = _checklist(
        academia, modulos, convite, agora, motivo_envio)
    dias_trial = None
    if academia.status == Academia.Status.TRIAL \
            and academia.trial_termina_em:
        dias_trial = max(0, math.ceil(
            (academia.trial_termina_em - agora).total_seconds() / 86400))
    return {
        "academia": academia,
        "config": configuracao_inicial(academia),
        "modulos": modulos,
        "modulos_ativos": [m["rotulo"] for m in modulos if m["ativo"]],
        "convite": convite,
        "convite_estado": estado_convite,
        "convite_rotulo": rotulo_convite,
        "convite_motivo_envio": motivo_envio,
        "checklist": checklist,
        "implantacao_feitos": feitos,
        "implantacao_pct": feitos * 20,
        "dias_trial": dias_trial,
        "trial_vencido": academia.trial_vencido_em(agora),
        "uso_alunos_ativos": academia.uso_alunos_ativos(),
        "limite_alunos_ativos": academia.limite_alunos_ativos,
        "status_rotulo": academia.status_efetivo_rotulo,
    }


def _academias_filtradas(request, fonte):
    busca = (fonte.get("q") or "").strip().lower()
    status = fonte.get("status") or ""
    plano = fonte.get("plano") or ""
    modulo = fonte.get("modulo") or ""
    if status not in STATUS_ROTULOS:
        status = ""
    if plano not in PLANOS_SAAS:
        plano = ""
    if modulo not in {nome for nome, *_ in MODULOS_PAGAMENTO}:
        modulo = ""
    academias = list(
        Academia.objects.prefetch_related(
            "configuracao", "modulos", "convites").order_by("nome"))
    agora = timezone.now()
    motivo_codigo = convites.motivo_envio_pendente()
    resumos = [_resumo_academia(academia, agora, motivo_codigo)
               for academia in academias]
    filtrados = []
    for resumo in resumos:
        academia = resumo["academia"]
        if status and academia.status != status:
            continue
        if plano and academia.plano_saas != plano:
            continue
        if modulo and not any(
                m["nome"] == modulo and m["ativo"]
                for m in resumo["modulos"]):
            continue
        if busca:
            texto = " ".join([
                academia.nome, academia.nome_responsavel, academia.slug,
                academia.email_responsavel, academia.documento,
            ]).lower()
            if busca not in texto:
                continue
        filtrados.append(resumo)
    filtros = {"q": fonte.get("q") or "", "status": status,
               "plano": plano, "modulo": modulo}
    return resumos, filtrados, filtros


# --- Dois fatores do dono (B07) ------------------------------------
# Sem a tabela da migration 0007, login segue como antes e a
# ativacao avisa que aguarda a migration. Dono sem 2FA ativo
# continua entrando e e convidado a ativar na area dele.

def _dois_fatores_do_usuario(usuario_id):
    """(registro_ou_None, tabela_existe)."""
    try:
        return DoisFatoresDono.do_usuario(
            usuario_id, using=_alias()), True
    except DatabaseError:
        return None, False


def _dois_fatores_ativo(usuario_id):
    registro, _existe = _dois_fatores_do_usuario(usuario_id)
    return registro if registro is not None and registro.ativo else None


def _codigo_dois_fatores_confere(registro, codigo):
    """TOTP ou codigo de recuperacao (uso unico, consumido)."""
    try:
        segredo = dois_fatores.decifrar_segredo(
            registro.segredo_cifrado)
    except Exception:
        logger.exception("Segredo 2FA do dono nao decifra")
        return False
    if dois_fatores.codigo_confere(segredo, codigo):
        return True
    confere, restantes = dois_fatores.consumir_codigo_recuperacao(
        registro.codigos_recuperacao, codigo)
    if confere:
        registro.codigos_recuperacao = restantes
        registro.save(update_fields=[
            "codigos_recuperacao", "atualizado_em"])
    return confere


def _concluir_login_dono(request, usuario):
    autenticacao.login_limpar_falhas(request, usuario["username"])
    autenticacao.login_limpar_falhas(
        request, usuario["username"], area="dono-2fa")
    request.session.flush()
    request.session["username"] = usuario["username"]
    request.session["user_id"] = usuario["id"]
    request.session["papel"] = autenticacao.PAPEL_DONO_PLATAFORMA
    return redirect("dono_dashboard")


@never_cache
def dono_login(request):
    """Login proprio do dono da plataforma (/dono/login/).

    Conta separada: so username da allowlist do ambiente, ativo e
    com senha conferida (hash forte ou legado migrado). Fora da
    allowlist -- inclusive admin/superusuario de academia -- a
    recusa e a mesma mensagem unica, sem enumerar. Sem allowlist
    configurada, ninguem entra e a tela diz isso com honestidade.
    """
    if request.session.get("papel") == autenticacao.PAPEL_DONO_PLATAFORMA \
            and autenticacao.eh_dono_plataforma(
                request.session.get("username")):
        return redirect("dono_dashboard")

    contexto = {"allowlist_configurada": autenticacao.allowlist_configurada()}
    pendente = request.session.get("dono_2fa_pendente") or {}
    if pendente.get("username"):
        contexto["dois_fatores"] = True
        contexto["username_pendente"] = pendente["username"]
    if request.method != "POST":
        return render(request, "plataforma/login_dono.html", contexto)

    if pendente.get("username") and "codigo" in request.POST:
        username = pendente["username"]
        codigo = request.POST.get("codigo") or ""
        if autenticacao.login_bloqueado(
                request, username, area="dono-2fa"):
            request.session.flush()
            contexto["error"] = autenticacao.LOGIN_BLOQUEIO
            contexto.pop("dois_fatores", None)
            return render(request, "plataforma/login_dono.html",
                          contexto, status=429)
        try:
            usuario = autenticacao.buscar_usuario(username)
        except Exception:
            usuario = None
        registro = _dois_fatores_ativo(
            usuario["id"]) if usuario else None
        if usuario and registro is not None and \
                autenticacao.eh_dono_plataforma(username) and \
                autenticacao.conta_ativa(usuario) and \
                _codigo_dois_fatores_confere(registro, codigo):
            return _concluir_login_dono(request, usuario)
        autenticacao.login_registrar_falha(
            request, username, area="dono-2fa")
        contexto["error"] = "Código inválido. Confira o aplicativo autenticador ou use um código de recuperação."
        return render(request, "plataforma/login_dono.html", contexto)

    username = (request.POST.get("username") or "").strip()
    password = request.POST.get("password") or ""

    if autenticacao.login_bloqueado(request, username):
        request.session.flush()
        contexto["error"] = autenticacao.LOGIN_BLOQUEIO
        return render(request, "plataforma/login_dono.html", contexto,
                      status=429)

    try:
        usuario = autenticacao.buscar_usuario(username)
    except Exception:
        logger.exception("Erro inesperado no login do dono")
        request.session.flush()
        contexto["error"] = ("Não foi possível entrar agora. "
                             "Tente de novo em alguns minutos.")
        return render(request, "plataforma/login_dono.html", contexto)

    if usuario and autenticacao.eh_dono_plataforma(username) and \
            autenticacao.conta_ativa(usuario) and \
            autenticacao.senha_confere_e_migra(usuario, password):
        autenticacao.login_limpar_falhas(request, username)
        if _dois_fatores_ativo(usuario["id"]) is not None:
            # Senha conferiu; falta o segundo fator. A sessao
            # pendente nao abre a area do dono.
            request.session.flush()
            request.session["dono_2fa_pendente"] = {
                "username": usuario["username"]}
            contexto["dois_fatores"] = True
            contexto["username_pendente"] = usuario["username"]
            return render(request, "plataforma/login_dono.html",
                          contexto)
        # Trocar de area limpa qualquer sessao anterior (academia).
        return _concluir_login_dono(request, usuario)

    autenticacao.login_registrar_falha(request, username)
    request.session.flush()
    contexto["error"] = autenticacao.LOGIN_ERRO_GENERICO
    return render(request, "plataforma/login_dono.html", contexto)


@require_POST
def dono_logout(request):
    """Sair da area do dono limpa a sessao inteira."""
    request.session.flush()
    return redirect("dono_login")


@never_cache
def dono_dashboard(request):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    disponivel = _plataforma_disponivel()
    registro_2fa, tabela_2fa = _dois_fatores_do_usuario(
        getattr(usuario, "pk", None))
    contexto = {
        "usuario_nome": usuario.username,
        "dois_fatores_ativo": bool(
            registro_2fa is not None and registro_2fa.ativo),
        "dois_fatores_disponivel": tabela_2fa,
        "disponivel": disponivel,
        "planos": PLANOS_SAAS,
        "modulos_opcoes": MODULOS_PAGAMENTO,
        "status_opcoes": Academia.Status.choices,
        "abrir": request.GET.get("abrir") or "",
        "aba": request.GET.get("aba") or "dados",
        "novo": request.GET.get("novo") == "1",
        "novo_valores": {},
        "erro_acao": "",
        "erro_motivo": "",
    }
    if not disponivel:
        contexto.update({
            "kpis": {"trial": 0, "trial_vencido": 0, "ativas": 0,
                     "suspensas": 0, "canceladas": 0, "convites": 0},
            "alertas": [], "resumos": [], "filtrados": [],
            "visiveis": [], "convites_pendentes": [], "auditoria": [],
            "filtros": {"q": "", "status": "", "plano": "",
                        "modulo": ""},
            "aud_filtros": {"academia": "", "categoria": ""},
            "categorias_auditoria": CATEGORIAS_AUDITORIA,
        })
        return render(request, "plataforma/dono.html", contexto)

    agora = timezone.now()
    resumos, filtrados, filtros = _academias_filtradas(request, request.GET)
    formulario_erro = request.session.get("dono_formulario_erro") or {}
    academia_erro = formulario_erro.get("academia_id")
    if (contexto["novo"] and academia_erro is None) or (
            academia_erro is not None
            and contexto["abrir"] == str(academia_erro)):
        formulario_erro = request.session.pop(
            "dono_formulario_erro", {}) or {}
        valores = formulario_erro.get("valores") or {}
        if academia_erro is None:
            contexto["novo_valores"] = valores
        else:
            contexto["erro_acao"] = valores.get("acao") or ""
            contexto["erro_motivo"] = valores.get("motivo") or ""
            for resumo in resumos:
                if resumo["academia"].pk != academia_erro:
                    continue
                resumo["valores_formulario"] = valores
                for campo in (
                        "nome", "slug", "documento", "nome_responsavel",
                        "email_responsavel", "telefone", "plano_saas"):
                    if campo in valores:
                        # Somente exibicao do erro; nada e gravado aqui.
                        setattr(resumo["academia"], campo, valores[campo])
                for campo in (
                        "vencimento", "vencimento_dia_fixo",
                        "assinaturas", "cobranca", "cadastro",
                        "tolerancia_atraso_dias", "bloqueio_acesso_dias"):
                    if campo in valores:
                        resumo["config"][campo] = valores[campo]
                if "matricula_cobrada" in valores:
                    resumo["config"]["matricula_cobrada"] = bool(
                        valores["matricula_cobrada"])
                break
    academias = [r["academia"] for r in resumos]
    convites_validos = [
        r for r in resumos if r["convite_estado"] == "pendente"]
    trial_vencendo = [
        r for r in resumos
        if r["dias_trial"] is not None and r["dias_trial"] <= 3
        and not r["trial_vencido"]]
    trial_vencido = [r for r in resumos if r["trial_vencido"]]
    convite_expirando = [
        r for r in convites_validos
        if r["convite"].expira_em <= agora + timedelta(days=2)]
    alertas = []
    for resumo in convite_expirando:
        dias = max(0, math.ceil(
            (resumo["convite"].expira_em - agora).total_seconds() / 86400))
        alertas.append({
            "tipo": "convite", "resumo": resumo,
            "titulo": f"Convite expirando: {resumo['academia'].nome}",
            "meta": (f"Convite de {resumo['academia'].nome_responsavel} "
                     f"({resumo['academia'].email_responsavel}) expira "
                     f"em {dias} dia(s). Reemita para renovar o prazo."),
            "aba": "convite"})
    for resumo in trial_vencendo:
        alertas.append({
            "tipo": "trial", "resumo": resumo,
            "titulo": f"Trial vencendo: {resumo['academia'].nome}",
            "meta": (f"Faltam {resumo['dias_trial']} dia(s) de trial "
                     f"no plano {resumo['academia'].plano_saas or '-'}. "
                     "Converta para ativa ou combine a prorrogacao."),
            "aba": "status"})
    for resumo in trial_vencido:
        alertas.append({
            "tipo": "trial_vencido", "resumo": resumo,
            "titulo": f"Trial vencido: {resumo['academia'].nome}",
            "meta": ("Período de teste encerrado; a academia está "
                     "somente leitura. Converta para ativa ou "
                     "prorrogue o trial."),
            "aba": "status"})
    for resumo in resumos:
        if resumo["academia"].status == Academia.Status.SUSPENSA:
            alertas.append({
                "tipo": "suspensa", "resumo": resumo,
                "titulo": f"Academia suspensa: {resumo['academia'].nome}",
                "meta": "Acesso pausado. Reative quando estiver resolvido.",
                "aba": "status"})

    aud_academia = request.GET.get("aud_academia") or ""
    aud_categoria = request.GET.get("aud_categoria") or ""
    if aud_categoria not in CATEGORIAS_AUDITORIA:
        aud_categoria = ""
    auditoria = AuditoriaPlataforma.objects.select_related("academia")
    if aud_academia.isdigit():
        auditoria = auditoria.filter(academia_id=int(aud_academia))
    else:
        aud_academia = ""
    if aud_categoria:
        auditoria = auditoria.filter(
            acao__in=CATEGORIAS_AUDITORIA[aud_categoria])
    registros = []
    for registro in auditoria[:8]:
        detalhes = registro.detalhes or {}
        texto = ACOES_ROTULOS.get(registro.acao, registro.acao)
        if registro.acao == "status_alterado" and detalhes.get("para"):
            texto = (f"alterou o status para "
                     f"{STATUS_ROTULOS.get(detalhes['para'], detalhes['para'])}")
            if detalhes.get("motivo"):
                texto += f" (motivo: {detalhes['motivo']})"
        if registro.acao in ("modulo_ativado", "modulo_desativado") \
                and detalhes.get("modulo"):
            rotulo = dict((nome, rotulo) for nome, rotulo, *_ in
                          MODULOS_PAGAMENTO).get(detalhes["modulo"],
                                                 detalhes["modulo"])
            verbo = "ativou" if registro.acao == "modulo_ativado" \
                else "desativou"
            texto = f"{verbo} o módulo {rotulo}"
        registros.append({"registro": registro, "texto": texto})

    contexto.update({
        "kpis": {
            "trial": sum(1 for r in resumos
                         if r["academia"].status
                         == Academia.Status.TRIAL
                         and not r["trial_vencido"]),
            "trial_vencido": len(trial_vencido),
            "ativas": sum(1 for a in academias
                          if a.status == Academia.Status.ATIVA),
            "suspensas": sum(1 for a in academias
                             if a.status == Academia.Status.SUSPENSA),
            "canceladas": sum(1 for a in academias
                              if a.status == Academia.Status.CANCELADA),
            "convites": len(convites_validos),
            "trial_vencendo": len(trial_vencendo),
            "convite_expirando": len(convite_expirando),
        },
        "alertas": alertas,
        "resumos": resumos,
        "filtrados": filtrados,
        "visiveis": filtrados[:3],
        "convites_pendentes": convites_validos,
        "auditoria": registros,
        "filtros": filtros,
        "aud_filtros": {"academia": aud_academia,
                        "categoria": aud_categoria},
        "categorias_auditoria": CATEGORIAS_AUDITORIA,
    })
    return render(request, "plataforma/dono.html", contexto)


def _emitir_convite(request, usuario, academia, acao="convite_criado"):
    """Revoga o pendente e emite outro, dentro da transacao.

    Retorna (convite, token). O token cru so vai para o e-mail em
    ``_tentar_enviar_convite``, depois do commit; nunca para log,
    auditoria ou tela.
    """
    convite, token = convites.emitir(
        academia, criado_por=_ator_fk(usuario))
    _auditar(request, usuario, acao, academia,
             {"email": academia.email_responsavel})
    return convite, token


def _tentar_enviar_convite(request, usuario, academia, convite, token):
    """Envia apos o commit e audita o resultado. (enviado, motivo)"""
    enviado, motivo = convites.tentar_enviar(
        request, academia, convite, token)
    with transaction.atomic(using=_alias()):
        if enviado:
            _auditar(request, usuario, "convite_enviado", academia,
                     {"email": convite.email})
        else:
            _auditar(request, usuario, "convite_envio_falhou",
                     academia,
                     {"email": convite.email, "motivo": motivo})
    return enviado, motivo


def _frase_envio(enviado, motivo, email):
    if enviado:
        return (f"Convite enviado por e-mail para {email}, válido "
                f"por {CONVITE_DIAS} dias.")
    rotulo = convites.MOTIVOS_ROTULOS.get(motivo, "envio pendente")
    return (f"Convite criado para {email}, válido por "
            f"{CONVITE_DIAS} dias, mas {rotulo}.")


def _revogar_admins(request, usuario, academia, motivo):
    """B03: desativa vinculos admin ativos, com auditoria.

    A sessao do admin revogado cai na proxima requisicao, porque
    o middleware revalida o vinculo a cada pedido.
    """
    revogados = (VinculoAcademia.objects.using(_alias())
                 .filter(academia=academia, papel="admin",
                         ativo=True)
                 .update(ativo=False))
    if revogados:
        _auditar(request, usuario, "admin_revogado", academia,
                 {"quantidade": revogados, "motivo": motivo})
    return revogados


@require_POST
def academia_revogar_admin(request, academia_id):
    """Revogacao manual do admin, na aba Responsavel e convite."""
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
    academia = get_object_or_404(Academia, pk=academia_id)
    with transaction.atomic(using=_alias()):
        revogados = _revogar_admins(
            request, usuario, academia, "manual")
    if revogados:
        messages.success(
            request,
            f"Acesso de admin de {academia.nome} revogado. "
            "A sessao atual dele cai na proxima acao.")
    else:
        messages.info(
            request,
            f"{academia.nome} nao tinha admin vinculado ativo.")
    return _voltar()


@require_POST
def academia_criar(request):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
    form = AcademiaForm(request.POST)
    if not form.is_valid():
        messages.error(request, _erros_do_formulario(form))
        return _voltar_com_erro(request)
    dados = form.cleaned_data
    try:
        with transaction.atomic(using=_alias()):
            academia = Academia.objects.create(
                nome=dados["nome"], slug=dados["slug"],
                documento=dados["documento"],
                nome_responsavel=dados["nome_responsavel"],
                email_responsavel=dados["email_responsavel"],
                telefone=dados["telefone"],
                plano_saas=dados["plano_saas"],
                status=Academia.Status.TRIAL,
                trial_termina_em=timezone.now()
                + timedelta(days=TRIAL_DIAS),
                criada_por=_ator_fk(usuario))
            ConfiguracaoAcademia.objects.create(
                academia=academia, matricula_cobrada=True,
                bloqueio_acesso_dias=15)
            _auditar(request, usuario, "academia_criada", academia,
                     {"plano_saas": academia.plano_saas})
            convite, token = _emitir_convite(request, usuario, academia)
    except IntegrityError:
        messages.error(
            request, "Já existe uma academia com esse slug. Ajuste o slug.")
        return _voltar_com_erro(request)
    enviado, motivo = _tentar_enviar_convite(
        request, usuario, academia, convite, token)
    messages.success(
        request,
        f"Academia {academia.nome} cadastrada em trial de {TRIAL_DIAS} "
        "dias. "
        + _frase_envio(enviado, motivo, academia.email_responsavel)
        + " Ela já aparece na lista; abra quando quiser conferir "
        "ou editar.")
    return _voltar()


@require_POST
def academia_editar(request, academia_id):
    """Salva dados e configuracao da academia (abas Dados/Config)."""
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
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
    dados = form.cleaned_data
    config_dados = config_form.cleaned_data
    campos = ["nome", "slug", "documento", "nome_responsavel",
              "email_responsavel", "telefone", "plano_saas"]
    alterados = [campo for campo in campos
                 if getattr(academia, campo) != dados[campo]]
    config_atual = configuracao_inicial(academia)
    config_alterada = any(
        config_atual.get(campo) != valor
        for campo, valor in config_dados.items())
    trocou_responsavel = (
        academia.nome_responsavel != dados["nome_responsavel"]
        or academia.email_responsavel != dados["email_responsavel"])
    convite = token = None
    try:
        with transaction.atomic(using=_alias()):
            for campo in campos:
                setattr(academia, campo, dados[campo])
            if config_alterada:
                academia.implantacao_config_revisada = True
            academia.save()
            if config_alterada:
                ConfiguracaoAcademia.objects.update_or_create(
                    academia=academia, defaults=config_dados)
                _auditar(request, usuario, "configuracao_atualizada",
                         academia, {"campos": sorted(config_dados)})
            if alterados:
                _auditar(request, usuario, "academia_editada", academia,
                         {"campos": alterados})
            if trocou_responsavel:
                _revogar_admins(request, usuario, academia,
                                "troca_responsavel")
                convite, token = _emitir_convite(
                    request, usuario, academia,
                    acao="convite_reemitido")
                _auditar(request, usuario, "responsavel_trocado",
                         academia,
                         {"email": academia.email_responsavel})
    except IntegrityError:
        messages.error(
            request, "Já existe uma academia com esse slug. Ajuste o slug.")
        return _voltar_com_erro(request, academia, "dados")
    if not alterados and not config_alterada:
        messages.info(request, "Nenhuma alteração para salvar.")
    elif trocou_responsavel:
        enviado, motivo = _tentar_enviar_convite(
            request, usuario, academia, convite, token)
        messages.success(
            request,
            "Alterações salvas e refletidas na lista e nos indicadores. "
            "O convite anterior foi invalidado e o acesso do admin "
            "anterior foi revogado. "
            + _frase_envio(enviado, motivo,
                           academia.email_responsavel))
    else:
        messages.success(
            request,
            "Alterações salvas e refletidas na lista, nos indicadores "
            "e na auditoria.")
    return _voltar()


@require_POST
def academia_modulo(request, academia_id, modulo):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
    if modulo not in {nome for nome, *_ in MODULOS_PAGAMENTO}:
        return render(request, "403.html", status=403)
    academia = get_object_or_404(Academia, pk=academia_id)
    ativo = request.POST.get("ativo")
    if ativo not in ("0", "1"):
        messages.error(request, "Estado do módulo inválido.")
        return _voltar_com_erro(request, academia, "modulos")
    ativo = ativo == "1"
    if ativo and not plataforma.modulo_implementado(modulo):
        rotulo = dict((nome, rotulo) for nome, rotulo, *_ in
                      MODULOS_PAGAMENTO)[modulo]
        messages.error(
            request,
            f"{rotulo} ainda não está implementado: a flag não foi "
            "ligada para não fingir que funciona. Ele entra em "
            "fase seguinte, atrás desta mesma flag.")
        return _voltar_com_erro(request, academia, "modulos")
    with transaction.atomic(using=_alias()):
        registro, _criado = ModuloAcademia.objects.update_or_create(
            academia=academia, modulo=modulo,
            defaults={"ativo": ativo,
                      "atualizado_por": _ator_fk(usuario)})
        _auditar(request, usuario,
                 "modulo_ativado" if ativo else "modulo_desativado",
                 academia, {"modulo": modulo})
    rotulo = dict((nome, rotulo) for nome, rotulo, *_ in
                  MODULOS_PAGAMENTO)[modulo]
    messages.success(
        request,
        f"Módulo {rotulo} {'ativado' if ativo else 'desativado'} "
        f"para {academia.nome}. Vale so para esta academia.")
    return _voltar()


@require_POST
def academia_status(request, academia_id):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
    academia = get_object_or_404(Academia, pk=academia_id)
    acao = request.POST.get("acao") or ""
    motivo = (request.POST.get("motivo") or "").strip()[:500]
    atual = academia.status
    destino = None
    if acao == "ativar" and atual == Academia.Status.TRIAL:
        destino = Academia.Status.ATIVA
    elif acao == "prorrogar_trial" and atual == Academia.Status.TRIAL:
        destino = Academia.Status.TRIAL
    elif acao == "suspender" and atual in (
            Academia.Status.TRIAL, Academia.Status.ATIVA):
        destino = Academia.Status.SUSPENSA
    elif acao == "cancelar" and atual != Academia.Status.CANCELADA:
        destino = Academia.Status.CANCELADA
    elif acao == "reativar" and atual == Academia.Status.SUSPENSA:
        destino = academia.status_anterior \
            if academia.status_anterior in (
                Academia.Status.TRIAL, Academia.Status.ATIVA) \
            else Academia.Status.ATIVA
    elif acao == "reativar" and atual == Academia.Status.CANCELADA:
        destino = Academia.Status.TRIAL
    if destino is None:
        messages.error(
            request,
            f"Transição inválida: não dá para {acao or 'alterar'} uma "
            f"academia {STATUS_ROTULOS.get(atual, atual).lower()}.")
        return _voltar_com_erro(request, academia, "status")
    if acao in ("suspender", "cancelar") and not motivo:
        messages.error(
            request, "Informe o motivo: ele fica registrado na auditoria.")
        return _voltar_com_erro(request, academia, "status")
    with transaction.atomic(using=_alias()):
        if acao in ("suspender", "cancelar"):
            academia.status_anterior = atual
        if acao == "reativar" and atual == Academia.Status.CANCELADA:
            academia.trial_termina_em = timezone.now() \
                + timedelta(days=TRIAL_DIAS)
            academia.status_anterior = ""
        if acao == "prorrogar_trial":
            base = max(timezone.now(),
                       academia.trial_termina_em or timezone.now())
            academia.trial_termina_em = base + timedelta(
                days=TRIAL_DIAS)
        academia.status = destino
        academia.save(update_fields=[
            "status", "status_anterior", "trial_termina_em",
            "atualizado_em"])
        _auditar(request, usuario, "status_alterado", academia,
                 {"de": atual, "para": destino, "motivo": motivo,
                  "acao": acao,
                  "trial_termina_em": (
                      academia.trial_termina_em.isoformat()
                      if academia.trial_termina_em else None)})
    if acao == "prorrogar_trial":
        messages.success(
            request,
            f"Trial de {academia.nome} prorrogado por "
            f"{TRIAL_DIAS} dias, até "
            f"{academia.trial_termina_em:%d/%m/%Y}. "
            "A operação volta a funcionar.")
    else:
        messages.success(
            request,
            f"{academia.nome} agora está "
            f"{STATUS_ROTULOS[destino].lower()}. Nada foi apagado.")
    return _voltar()


@require_POST
def academia_convite(request, academia_id, acao):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
    academia = get_object_or_404(Academia, pk=academia_id)
    atual = _convite_atual(academia)
    estado, _rotulo = _convite_estado(atual, timezone.now())
    if acao == "reenviar":
        if estado == "aceito":
            messages.error(
                request,
                "O responsável já aceitou o convite. Para trocar o "
                "responsavel, edite os dados da academia.")
            return _voltar_com_erro(request, academia, "convite")
        with transaction.atomic(using=_alias()):
            convite, token = _emitir_convite(
                request, usuario, academia, acao="convite_reemitido")
        enviado, motivo = _tentar_enviar_convite(
            request, usuario, academia, convite, token)
        messages.success(
            request,
            _frase_envio(enviado, motivo, academia.email_responsavel)
            + " O convite anterior deixou de valer.")
    elif acao == "cancelar":
        if estado not in ("pendente", "expirado") or atual is None \
                or atual.status != ConviteAcademia.Status.PENDENTE:
            messages.error(
                request, "Não há convite pendente para cancelar.")
            return _voltar_com_erro(request, academia, "convite")
        with transaction.atomic(using=_alias()):
            atual.revogar()
            _auditar(request, usuario, "convite_cancelado", academia,
                     {"email": atual.email})
        messages.success(
            request,
            "Convite cancelado: o link anterior deixa de funcionar.")
    else:
        return render(request, "403.html", status=403)
    return _voltar()


@require_POST
def academia_implantacao(request, academia_id, item):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
    campos = {"dados": "implantacao_dados_conferidos",
              "config": "implantacao_config_revisada"}
    if item not in campos:
        return render(request, "403.html", status=403)
    academia = get_object_or_404(Academia, pk=academia_id)
    campo = campos[item]
    with transaction.atomic(using=_alias()):
        setattr(academia, campo, not getattr(academia, campo))
        academia.save(update_fields=[campo, "atualizado_em"])
        _auditar(request, usuario, "implantacao_atualizada", academia,
                 {"item": item, "feito": getattr(academia, campo)})
    messages.success(
        request,
        f"Implantação de {academia.nome} atualizada e refletida "
        "na lista e na auditoria.")
    return _voltar()


@require_POST
def academias_csv(request):
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not _plataforma_disponivel():
        return _indisponivel(request)
    _resumos, filtrados, filtros = _academias_filtradas(
        request, request.POST)
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = \
        'attachment; filename="erp-way-academias.csv"'
    resposta.write("\ufeff")
    escritor = csv.writer(resposta, delimiter=";")
    escritor.writerow([
        "Academia", "Slug", "Documento", "Responsavel", "Email",
        "Telefone", "Plano SaaS", "Status", "Convite", "Implantacao",
        "Modulos ativos"])
    for resumo in filtrados:
        academia = resumo["academia"]
        escritor.writerow([
            academia.nome, academia.slug, academia.documento,
            academia.nome_responsavel, academia.email_responsavel,
            academia.telefone, academia.plano_saas,
            resumo["status_rotulo"], resumo["convite_rotulo"],
            f"{resumo['implantacao_feitos']}/5",
            ", ".join(resumo["modulos_ativos"])])
    with transaction.atomic(using=_alias()):
        _auditar(request, usuario, "exportacao_csv", None,
                 {"filtros": filtros, "linhas": len(filtrados)})
    return resposta


@never_cache
def dono_dois_fatores(request):
    """Ativar/confirmar/desativar o 2FA da conta do dono (B07).

    Ativacao mostra QR e segredo uma unica vez e so liga depois
    da confirmacao por codigo; os codigos de recuperacao tambem
    aparecem uma unica vez (no banco, so hash). Desativar exige
    senha atual + codigo valido. Sem a chave de cifra no
    ambiente ou sem a tabela da migration 0007, nada grava e a
    tela diz o motivo.
    """
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    registro, tabela_existe = _dois_fatores_do_usuario(
        getattr(usuario, "pk", None))
    contexto = {
        "usuario_nome": usuario.username,
        "tabela_existe": tabela_existe,
        "chave_configurada": dois_fatores.chave_configurada(),
        "ativo": bool(registro is not None and registro.ativo),
        "pendente": bool(registro is not None and not registro.ativo),
        "segredo": "",
        "qr": "",
        "codigos_recuperacao": [],
        "erro": "",
    }
    if request.method != "POST":
        return render(request, "plataforma/dois_fatores.html", contexto)
    if not tabela_existe:
        contexto["erro"] = (
            "A tabela de dois fatores ainda não foi aplicada "
            "(migration 0007). Nada foi gravado.")
        return render(request, "plataforma/dois_fatores.html", contexto)
    acao = request.POST.get("acao") or ""

    if acao == "iniciar":
        if contexto["ativo"]:
            contexto["erro"] = "Os dois fatores já estão ativos."
            return render(
                request, "plataforma/dois_fatores.html", contexto)
        if not dois_fatores.chave_configurada():
            contexto["erro"] = (
                "Defina ERP_2FA_ENCRYPTION_KEY no .env e reinicie "
                "o servidor para ativar os dois fatores.")
            return render(
                request, "plataforma/dois_fatores.html", contexto)
        segredo = dois_fatores.gerar_segredo()
        codigos = dois_fatores.gerar_codigos_recuperacao()
        DoisFatoresDono.objects.using(_alias()).update_or_create(
            usuario_id=usuario.pk,
            defaults={
                "segredo_cifrado":
                    dois_fatores.cifrar_segredo(segredo),
                "ativo": False,
                "codigos_recuperacao": [
                    dois_fatores.hash_codigo_recuperacao(codigo)
                    for codigo in codigos],
                "ativado_em": None,
            })
        _auditar(request, usuario, "dois_fatores_iniciado")
        contexto.update({
            "pendente": True,
            "segredo": segredo,
            "qr": dois_fatores.qr_svg_data_uri(
                usuario.username, segredo),
            "codigos_recuperacao": codigos,
        })
        return render(request, "plataforma/dois_fatores.html", contexto)

    if acao == "confirmar":
        codigo = request.POST.get("codigo") or ""
        if registro is None or registro.ativo:
            contexto["erro"] = "Nenhuma ativação pendente."
            return render(
                request, "plataforma/dois_fatores.html", contexto)
        try:
            segredo = dois_fatores.decifrar_segredo(
                registro.segredo_cifrado)
        except Exception:
            segredo = ""
        if not dois_fatores.codigo_confere(segredo, codigo):
            contexto["erro"] = (
                "Código inválido. Confira o aplicativo "
                "autenticador e tente de novo.")
            return render(
                request, "plataforma/dois_fatores.html", contexto)
        registro.ativo = True
        registro.ativado_em = timezone.now()
        registro.save(update_fields=[
            "ativo", "ativado_em", "atualizado_em"])
        _auditar(request, usuario, "dois_fatores_ativado")
        messages.success(
            request, "Dois fatores ativados para a conta do dono.")
        return redirect("dono_dois_fatores")

    if acao == "desativar":
        password = request.POST.get("password") or ""
        codigo = request.POST.get("codigo") or ""
        conta = autenticacao.buscar_usuario(usuario.username)
        if registro is None or not registro.ativo:
            contexto["erro"] = "Os dois fatores não estão ativos."
            return render(
                request, "plataforma/dois_fatores.html", contexto)
        if not conta or not autenticacao.senha_confere_e_migra(
                conta, password):
            contexto["erro"] = "Senha atual inválida."
            return render(
                request, "plataforma/dois_fatores.html", contexto)
        if not _codigo_dois_fatores_confere(registro, codigo):
            contexto["erro"] = "Código inválido."
            return render(
                request, "plataforma/dois_fatores.html", contexto)
        registro.delete()
        _auditar(request, usuario, "dois_fatores_desativado")
        messages.success(
            request, "Dois fatores desativados para a conta do dono.")
        return redirect("dono_dois_fatores")

    contexto["erro"] = "Ação desconhecida."
    return render(request, "plataforma/dois_fatores.html", contexto)
