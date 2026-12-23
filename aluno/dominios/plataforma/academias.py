"""Plataforma: gestao das academias pelo dono.

Cadastrar, editar, modulos, status, convite, implantacao e
revogacao de admin, sem entrar na conta da academia.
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

from ..contas import autenticacao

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


from . import base_dono
from .base_dono import _academias_filtradas, _alias, _ator_fk, _auditar, _convite_atual, _convite_estado, _emitir_convite, _erros_do_formulario, _frase_envio, _gate, _indisponivel, _revogar_admins, _tentar_enviar_convite, _voltar, _voltar_com_erro


@require_POST
def academia_revogar_admin(request, academia_id):
    """Revogacao manual do admin, na aba Responsavel e convite."""
    usuario, recusa = _gate(request)
    if recusa is not None:
        return recusa
    if not base_dono._plataforma_disponivel():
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
    if not base_dono._plataforma_disponivel():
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
    if not base_dono._plataforma_disponivel():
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
    if not base_dono._plataforma_disponivel():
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
    if not base_dono._plataforma_disponivel():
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
    if not base_dono._plataforma_disponivel():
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
    if not base_dono._plataforma_disponivel():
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
    if not base_dono._plataforma_disponivel():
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
