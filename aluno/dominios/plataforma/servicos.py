"""Servicos da plataforma: academias do dono, sem request.

View confere o gate do dono, valida formulario e traduz
Resultado/ErroDominio no modal/redirect de sempre. Ator e IP
sao explicitos; auditoria continua em cada operacao.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from ..core.servicos import ErroDominio, Resultado
from ..plataforma import plataforma
from ..plataforma.forms_plataforma import (
    MODULOS_PAGAMENTO, configuracao_inicial,
)
from ...models_plataforma import (
    Academia, ConfiguracaoAcademia, ConviteAcademia, ModuloAcademia,
)
from .base_dono import (
    STATUS_ROTULOS, TRIAL_DIAS, _alias, _ator_fk, _auditar,
    _convite_atual, _convite_estado, _emitir_convite, _frase_envio,
    _revogar_admins, _tentar_enviar_convite,
)

def revogar_admin(usuario, ip, academia_id):
    """Revogacao manual do admin, na aba Responsavel e convite."""
    academia = get_object_or_404(Academia, pk=academia_id)
    with transaction.atomic(using=_alias()):
        revogados = _revogar_admins(
            ip, usuario, academia, "manual")
    if revogados:
        return Resultado(mensagem=(
            f"Acesso de admin de {academia.nome} revogado. "
            "A sessao atual dele cai na proxima acao."))
    return Resultado(
        mensagem=f"{academia.nome} nao tinha admin vinculado ativo.",
        dados={'nivel': 'info'})

def criar_academia(usuario, ip, base_url, dados):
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
            _auditar(ip, usuario, "academia_criada", academia,
                     {"plano_saas": academia.plano_saas})
            convite, token = _emitir_convite(ip, usuario, academia)
    except IntegrityError:
        raise ErroDominio(
            "Já existe uma academia com esse slug. Ajuste o slug.",
            dados={'aba': None, 'academia': None})
    enviado, motivo = _tentar_enviar_convite(
        ip, base_url, usuario, academia, convite, token)
    return Resultado(mensagem=f"Academia {academia.nome} cadastrada em trial de {TRIAL_DIAS} "
        "dias. "
        + _frase_envio(enviado, motivo, academia.email_responsavel)
        + " Ela já aparece na lista; abra quando quiser conferir "
        "ou editar.")

def editar_academia(usuario, ip, base_url, academia,
                    dados, config_dados):
    """Salva dados e configuracao da academia (abas Dados/Config)."""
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
                _auditar(ip, usuario, "configuracao_atualizada",
                         academia, {"campos": sorted(config_dados)})
            if alterados:
                _auditar(ip, usuario, "academia_editada", academia,
                         {"campos": alterados})
            if trocou_responsavel:
                _revogar_admins(ip, usuario, academia,
                                "troca_responsavel")
                convite, token = _emitir_convite(
                    ip, usuario, academia,
                    acao="convite_reemitido")
                _auditar(ip, usuario, "responsavel_trocado",
                         academia,
                         {"email": academia.email_responsavel})
    except IntegrityError:
        raise ErroDominio(
            "Já existe uma academia com esse slug. Ajuste o slug.",
            dados={'aba': 'dados', 'academia': academia})
    if not alterados and not config_alterada:
        return Resultado(mensagem="Nenhuma alteração para salvar.",
                         dados={'nivel': 'info'})
    elif trocou_responsavel:
        enviado, motivo = _tentar_enviar_convite(
            ip, base_url, usuario, academia, convite, token)
        return Resultado(mensagem=(
            "Alterações salvas e refletidas na lista e nos indicadores. "
            "O convite anterior foi invalidado e o acesso do admin "
            "anterior foi revogado. "
            + _frase_envio(enviado, motivo,
                           academia.email_responsavel)))
    else:
        return Resultado(mensagem=(
            "Alterações salvas e refletidas na lista, nos indicadores "
            "e na auditoria."))

def alternar_modulo(usuario, ip, academia_id, modulo, ativo_bruto):
    if modulo not in {nome for nome, *_ in MODULOS_PAGAMENTO}:
        raise ErroDominio('', status=403)
    academia = get_object_or_404(Academia, pk=academia_id)
    ativo = ativo_bruto
    if ativo not in ("0", "1"):
        raise ErroDominio("Estado do módulo inválido.",
                          dados={'aba': 'modulos', 'academia': academia})
    ativo = ativo == "1"
    if ativo and not plataforma.modulo_implementado(modulo):
        rotulo = dict((nome, rotulo) for nome, rotulo, *_ in
                      MODULOS_PAGAMENTO)[modulo]
        raise ErroDominio(
            f"{rotulo} ainda não está implementado: a flag não foi "
            "ligada para não fingir que funciona. Ele entra em "
            "fase seguinte, atrás desta mesma flag.",
            dados={'aba': 'modulos', 'academia': academia})
    with transaction.atomic(using=_alias()):
        registro, _criado = ModuloAcademia.objects.update_or_create(
            academia=academia, modulo=modulo,
            defaults={"ativo": ativo,
                      "atualizado_por": _ator_fk(usuario)})
        _auditar(ip, usuario,
                 "modulo_ativado" if ativo else "modulo_desativado",
                 academia, {"modulo": modulo})
    rotulo = dict((nome, rotulo) for nome, rotulo, *_ in
                  MODULOS_PAGAMENTO)[modulo]
    return Resultado(mensagem=f"Módulo {rotulo} {'ativado' if ativo else 'desativado'} "
        f"para {academia.nome}. Vale so para esta academia.")

def alterar_status(usuario, ip, academia_id, acao, motivo_bruto):
    academia = get_object_or_404(Academia, pk=academia_id)
    acao = acao or ""
    motivo = (motivo_bruto or "").strip()[:500]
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
        raise ErroDominio(
            f"Transição inválida: não dá para {acao or 'alterar'} uma "
            f"academia {STATUS_ROTULOS.get(atual, atual).lower()}.",
            dados={'aba': 'status', 'academia': academia})
    if acao in ("suspender", "cancelar") and not motivo:
        raise ErroDominio(
            "Informe o motivo: ele fica registrado na auditoria.",
            dados={'aba': 'status', 'academia': academia})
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
        _auditar(ip, usuario, "status_alterado", academia,
                 {"de": atual, "para": destino, "motivo": motivo,
                  "acao": acao,
                  "trial_termina_em": (
                      academia.trial_termina_em.isoformat()
                      if academia.trial_termina_em else None)})
    if acao == "prorrogar_trial":
        return Resultado(mensagem=(
            f"Trial de {academia.nome} prorrogado por "
            f"{TRIAL_DIAS} dias, até "
            f"{academia.trial_termina_em:%d/%m/%Y}. "
            "A operação volta a funcionar."))
    else:
        return Resultado(mensagem=(
            f"{academia.nome} agora está "
            f"{STATUS_ROTULOS[destino].lower()}. Nada foi apagado."))

def gerenciar_convite(usuario, ip, base_url, academia_id, acao):
    academia = get_object_or_404(Academia, pk=academia_id)
    atual = _convite_atual(academia)
    estado, _rotulo = _convite_estado(atual, timezone.now())
    if acao == "reenviar":
        if estado == "aceito":
            raise ErroDominio(
                "O responsável já aceitou o convite. Para trocar o "
                "responsavel, edite os dados da academia.",
                dados={'aba': 'convite', 'academia': academia})
        with transaction.atomic(using=_alias()):
            convite, token = _emitir_convite(
                ip, usuario, academia, acao="convite_reemitido")
        enviado, motivo = _tentar_enviar_convite(
            ip, base_url, usuario, academia, convite, token)
        return Resultado(mensagem=(
            _frase_envio(enviado, motivo, academia.email_responsavel)
            + " O convite anterior deixou de valer."))
    elif acao == "cancelar":
        if estado not in ("pendente", "expirado") or atual is None \
                or atual.status != ConviteAcademia.Status.PENDENTE:
            raise ErroDominio(
                "Não há convite pendente para cancelar.",
                dados={'aba': 'convite', 'academia': academia})
        with transaction.atomic(using=_alias()):
            atual.revogar()
            _auditar(ip, usuario, "convite_cancelado", academia,
                     {"email": atual.email})
        return Resultado(mensagem=(
            "Convite cancelado: o link anterior deixa de funcionar."))
    raise ErroDominio('', status=403)

def alternar_implantacao(usuario, ip, academia_id, item):
    campos = {"dados": "implantacao_dados_conferidos",
              "config": "implantacao_config_revisada"}
    if item not in campos:
        raise ErroDominio('', status=403)
    academia = get_object_or_404(Academia, pk=academia_id)
    campo = campos[item]
    with transaction.atomic(using=_alias()):
        setattr(academia, campo, not getattr(academia, campo))
        academia.save(update_fields=[campo, "atualizado_em"])
        _auditar(ip, usuario, "implantacao_atualizada", academia,
                 {"item": item, "feito": getattr(academia, campo)})
    return Resultado(mensagem=f"Implantação de {academia.nome} atualizada e refletida "
        "na lista e na auditoria.")

def _celula_csv_segura(valor):
    texto = "" if valor is None else str(valor)
    if texto.lstrip()[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + texto
    return texto


def linhas_csv(usuario, ip, filtrados, filtros):
    linhas = [[
        "Academia", "Slug", "Documento", "Responsavel", "Email",
        "Telefone", "Plano SaaS", "Status", "Convite", "Implantacao",
        "Modulos ativos"]]
    for resumo in filtrados:
        academia = resumo["academia"]
        linhas.append([_celula_csv_segura(celula) for celula in [
            academia.nome, academia.slug, academia.documento,
            academia.nome_responsavel, academia.email_responsavel,
            academia.telefone, academia.plano_saas,
            resumo["status_rotulo"], resumo["convite_rotulo"],
            f"{resumo['implantacao_feitos']}/5",
            ", ".join(resumo["modulos_ativos"])]])
    with transaction.atomic(using=_alias()):
        _auditar(ip, usuario, "exportacao_csv", None,
                 {"filtros": filtros, "linhas": len(filtrados)})
    return linhas
