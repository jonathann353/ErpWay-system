"""Plataforma: base da area do dono (guarda, convite, resumo).

Papel proprio ``dono_plataforma``, separado do admin da
academia; superuser nao concede acesso.
"""

import csv
import ipaddress
import logging
import math
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import DatabaseError, IntegrityError, connections, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from ..contas import autenticacao
from ..core import dispositivos, schema

from ..contas import convites

from ..plataforma import dois_fatores

from ..plataforma import plataforma
from ..plataforma.forms_plataforma import (
    MODULOS_PAGAMENTO,
    PLANOS_SAAS,
    AcademiaForm,
    ConfiguracaoForm,
    configuracao_inicial,
    modulos_pagamento_efetivos,
)
from ...models_plataforma import (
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
               "admin_revogado", "logo_atualizado",
               "logo_removido"),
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
    "logo_atualizado": "atualizou o logo da academia",
    "logo_removido": "removeu o logo da academia",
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


def _estado_plataforma():
    """disponivel/ausente/transitorio das tabelas da plataforma."""
    return schema.estado_tabelas(_alias(), TABELAS_PLATAFORMA)


def _plataforma_disponivel():
    """True somente com as 5 tabelas confirmadas no alias certo."""
    return _estado_plataforma() == schema.DISPONIVEL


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
        # M08 fail-closed: com banco configurado, falha ao
        # confirmar a conta nao vira acesso pela sessao.
        if "erp" in settings.DATABASES:
            return None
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


def _auditar(ip_ou_request, usuario, acao, academia=None, detalhes=None):
    """Auditoria com IP explicito (Fase 3); request antigo aceito."""
    ip = (_ip(ip_ou_request)
          if hasattr(ip_ou_request, "META") else ip_ou_request)
    AuditoriaPlataforma.registrar(
        acao, academia=academia, ator=_ator_fk(usuario),
        entidade="academia" if academia else "",
        entidade_id=academia.pk if academia else "",
        detalhes=detalhes or {}, ip=ip,
        ator_rotulo=usuario.username)


def _gate(request, exigir_2fa=True):
    """(usuario, resposta_de_recusa) -- um dos dois vem preenchido.

    M04: dono sem 2FA ativo so alcanca a ativacao (e o logout,
    que nao passa aqui); dashboard e acoes redirecionam para a
    ativacao guiada. Sem trancar: a tela explica e ativa.
    """
    usuario = _usuario_dono(request)
    if usuario is None:
        return None, render(request, "403.html", status=403)
    if exigir_2fa and _dois_fatores_ativo(
            getattr(usuario, "pk", None)) is None:
        return None, redirect("dono_dois_fatores")
    return usuario, None


def _indisponivel(request, estado=None):
    if estado == schema.TRANSITORIO:
        messages.error(
            request,
            "Não foi possível confirmar o banco da plataforma agora. "
            "Nada foi gravado; tente de novo em alguns instantes.")
    else:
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


def _resumo_assinatura(academia):
    try:
        from . import cobranca_saas
        return cobranca_saas.resumo(academia)
    except Exception:
        return {"disponivel": False, "assinatura": None,
                "cobrancas": [], "pendente": None}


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
        "assinatura_saas": _resumo_assinatura(academia),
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
    from ..core import imagens
    logos = imagens.mapa_urls_das_academias(
        [academia.pk for academia in academias])
    for academia in academias:
        academia.logo_url = logos.get(academia.pk, "")
        academia.logo_disponivel = imagens.disponivel()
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


def _coluna_passo_totp():
    return schema.estado_colunas(
        _alias(), "plataforma_dois_fatores_dono",
        ("ultimo_passo_totp",)) == schema.DISPONIVEL


def _dois_fatores_do_usuario(usuario_id):
    """(registro_ou_None, tabela_existe).

    Tabela ausente e falha transitória são estados diferentes:
    na falha, a tela não afirma que a migration falta. Antes da
    0015 a coluna do anti-reuso e adiada (defer): nenhuma leitura
    quebra e o passo aceito fica no cache compartilhado.
    """
    estado = schema.estado_tabelas(
        _alias(), ("plataforma_dois_fatores_dono",))
    if estado == schema.AUSENTE:
        return None, False
    try:
        consulta = DoisFatoresDono.objects.using(_alias())
        if not _coluna_passo_totp():
            consulta = consulta.defer("ultimo_passo_totp")
        return consulta.filter(
            usuario_id=usuario_id).first(), estado == schema.DISPONIVEL
    except DatabaseError:
        return None, estado == schema.DISPONIVEL


def _dois_fatores_ativo(usuario_id):
    registro, _existe = _dois_fatores_do_usuario(usuario_id)
    return registro if registro is not None and registro.ativo else None


def _consumir_passo_totp(registro, passo):
    """True uma unica vez por passo (M04), mesmo em corrida."""
    if _coluna_passo_totp():
        atualizados = DoisFatoresDono.objects.using(_alias()).filter(
            pk=registro.pk).filter(
            Q(ultimo_passo_totp__isnull=True)
            | Q(ultimo_passo_totp__lt=passo)).update(
            ultimo_passo_totp=passo)
        if atualizados:
            registro.ultimo_passo_totp = passo
        return bool(atualizados)
    # Pre-0015: cache compartilhado (Redis em staging/producao;
    # locmem degrada por processo, como o rate limit).
    chave = f"dono-2fa-passo:{registro.usuario_id}:{passo}"
    return cache.add(chave, 1, timeout=180)


def _codigo_dois_fatores_confere(registro, codigo):
    """TOTP de uso unico ou codigo de recuperacao (consumido)."""
    try:
        segredo = dois_fatores.decifrar_segredo(
            registro.segredo_cifrado)
    except Exception:
        logger.exception("Segredo 2FA do dono nao decifra")
        return False
    passo = dois_fatores.passo_do_codigo(segredo, codigo)
    if passo is not None:
        return _consumir_passo_totp(registro, passo)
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
    return dispositivos.vincular_primeiro_acesso(
        request, redirect("dono_dashboard"))


def _emitir_convite(ip, usuario, academia, acao="convite_criado"):
    """Revoga o pendente e emite outro, dentro da transacao.

    Retorna (convite, token). O token cru so vai para o e-mail em
    ``_tentar_enviar_convite``, depois do commit; nunca para log,
    auditoria ou tela.
    """
    convite, token = convites.emitir(
        academia, criado_por=_ator_fk(usuario))
    _auditar(ip, usuario, acao, academia,
             {"email": academia.email_responsavel})
    return convite, token


def _tentar_enviar_convite(ip, base_url, usuario, academia,
                           convite, token):
    """Envia apos o commit e audita o resultado. (enviado, motivo)"""
    enviado, motivo = convites.tentar_enviar(
        base_url, academia, convite, token)
    with transaction.atomic(using=_alias()):
        if enviado:
            _auditar(ip, usuario, "convite_enviado", academia,
                     {"email": convite.email})
        else:
            _auditar(ip, usuario, "convite_envio_falhou",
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


def _revogar_admins(ip, usuario, academia, motivo):
    """B03: desativa vinculos admin ativos, com auditoria.

    A sessao do admin revogado cai na proxima requisicao, porque
    o middleware revalida o vinculo a cada pedido.
    """
    revogados = (VinculoAcademia.objects.using(_alias())
                 .filter(academia=academia, papel="admin",
                         ativo=True)
                 .update(ativo=False))
    if revogados:
        _auditar(ip, usuario, "admin_revogado", academia,
                 {"quantidade": revogados, "motivo": motivo})
    return revogados
