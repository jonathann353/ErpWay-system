"""Servicos do dono: login, dashboard e 2FA, sem request.

Papel proprio separado do admin da academia; superuser nao
concede acesso. A view guarda sessao/template; aqui fica a
regra (allowlist, rate limit, KPIs, alertas, TOTP).
"""

import logging
import math
from datetime import timedelta

from django.db import DatabaseError
from django.utils import timezone

from ..contas import autenticacao
from ..core import schema
from ..core.servicos import Resultado
from ..plataforma import dois_fatores
from ..plataforma.forms_plataforma import MODULOS_PAGAMENTO, PLANOS_SAAS
from ...models_plataforma import (
    Academia, AuditoriaPlataforma, DoisFatoresDono,
)
from . import base_dono
from .base_dono import (
    _academias_filtradas, _alias, _auditar,
    _codigo_dois_fatores_confere, _coluna_passo_totp,
    _consumir_passo_totp,
    _dois_fatores_ativo, _dois_fatores_do_usuario,
)

logger = logging.getLogger(__name__)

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


def autenticar_dono(dados_post, pendente, ip):
    """Login proprio do dono da plataforma (/dono/login/).

    Conta separada: so username da allowlist do ambiente, ativo e
    com senha conferida (hash forte ou legado migrado). Fora da
    allowlist -- inclusive admin/superusuario de academia -- a
    recusa e a mesma mensagem unica, sem enumerar. Sem allowlist
    configurada, ninguem entra e a tela diz isso com honestidade.
    """
    contexto = {"allowlist_configurada": autenticacao.allowlist_configurada()}
    pendente = pendente or {}
    if pendente.get("username"):
        contexto["dois_fatores"] = True
        contexto["username_pendente"] = pendente["username"]
    if dados_post is None:
        return Resultado(dados={"contexto": contexto})

    if pendente.get("username") and "codigo" in dados_post:
        username = pendente["username"]
        codigo = dados_post.get("codigo") or ""
        if autenticacao.login_bloqueado(
                ip, username, area="dono-2fa"):
            contexto["error"] = autenticacao.LOGIN_BLOQUEIO
            contexto.pop("dois_fatores", None)
            return Resultado(dados={"contexto": contexto,
                                    "status": 429,
                                    "limpar_sessao": True})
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
            return Resultado(dados={
                "sessao": {"username": usuario["username"],
                           "user_id": usuario["id"],
                           "papel": autenticacao.PAPEL_DONO_PLATAFORMA},
                "limpar_falhas": username})
        autenticacao.login_registrar_falha(
            ip, username, area="dono-2fa")
        contexto["error"] = "Código inválido. Confira o aplicativo autenticador ou use um código de recuperação."
        return Resultado(dados={"contexto": contexto})

    username = (dados_post.get("username") or "").strip()
    password = dados_post.get("password") or ""

    if autenticacao.login_bloqueado(ip, username):
        contexto["error"] = autenticacao.LOGIN_BLOQUEIO
        return Resultado(dados={"contexto": contexto, "status": 429,
                                "limpar_sessao": True})

    try:
        usuario = autenticacao.buscar_usuario(username)
    except Exception:
        logger.exception("Erro inesperado no login do dono")
        contexto["error"] = ("Não foi possível entrar agora. "
                             "Tente de novo em alguns minutos.")
        return Resultado(dados={"contexto": contexto,
                                "limpar_sessao": True})

    if usuario and autenticacao.eh_dono_plataforma(username) and \
            autenticacao.conta_ativa(usuario) and \
            autenticacao.senha_confere_e_migra(usuario, password):
        autenticacao.login_limpar_falhas(ip, username)
        if _dois_fatores_ativo(usuario["id"]) is not None:
            # Senha conferiu; falta o segundo fator. A sessao
            # pendente nao abre a area do dono.
            contexto["dois_fatores"] = True
            contexto["username_pendente"] = usuario["username"]
            return Resultado(dados={
                "contexto": contexto, "limpar_sessao": True,
                "pendente": {"username": usuario["username"]}})
        # Trocar de area limpa qualquer sessao anterior (academia).
        return Resultado(dados={
            "sessao": {"username": usuario["username"],
                       "user_id": usuario["id"],
                       "papel": autenticacao.PAPEL_DONO_PLATAFORMA},
            "limpar_falhas": username})

    autenticacao.login_registrar_falha(ip, username)
    contexto["error"] = autenticacao.LOGIN_ERRO_GENERICO
    return Resultado(dados={"contexto": contexto,
                            "limpar_sessao": True})


def _resumo_assinatura_sistema():
    try:
        from . import cobranca_saas
        return cobranca_saas.resumo_plataforma()
    except Exception:
        return {"disponivel": False}


def contexto_dashboard(usuario, parametros,
                       formulario_erro):
    estado_plataforma = base_dono._estado_plataforma()
    disponivel = estado_plataforma == schema.DISPONIVEL
    registro_2fa, tabela_2fa = _dois_fatores_do_usuario(
        getattr(usuario, "pk", None))
    contexto = {
        "usuario_nome": usuario.username,
        "dois_fatores_ativo": bool(
            registro_2fa is not None and registro_2fa.ativo),
        "dois_fatores_disponivel": tabela_2fa,
        "disponivel": disponivel,
        "estado_plataforma": estado_plataforma,
        "plataforma_transitoria": (
            estado_plataforma == schema.TRANSITORIO),
        "planos": PLANOS_SAAS,
        "assinatura_sistema": _resumo_assinatura_sistema(),
        "modulos_opcoes": MODULOS_PAGAMENTO,
        "status_opcoes": Academia.Status.choices,
        "abrir": parametros.get("abrir") or "",
        "aba": parametros.get("aba") or "dados",
        "novo": parametros.get("novo") == "1",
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
        return contexto, False

    agora = timezone.now()
    try:
        resumos, filtrados, filtros = _academias_filtradas(
            None, parametros)
    except DatabaseError:
        # Tabelas confirmadas, leitura falhou: transitório (503),
        # nunca "migration não aplicada" nem zero inventado.
        contexto.update({
            "disponivel": False,
            "estado_plataforma": schema.TRANSITORIO,
            "plataforma_transitoria": True,
            "kpis": {"trial": 0, "trial_vencido": 0, "ativas": 0,
                     "suspensas": 0, "canceladas": 0, "convites": 0},
            "alertas": [], "resumos": [], "filtrados": [],
            "visiveis": [], "convites_pendentes": [], "auditoria": [],
            "filtros": {"q": "", "status": "", "plano": "",
                        "modulo": ""},
            "aud_filtros": {"academia": "", "categoria": ""},
            "categorias_auditoria": CATEGORIAS_AUDITORIA,
        })
        return contexto, False
    formulario_erro = formulario_erro or {}
    consumir_erro = False
    academia_erro = formulario_erro.get("academia_id")
    if (contexto["novo"] and academia_erro is None) or (
            academia_erro is not None
            and contexto["abrir"] == str(academia_erro)):
        consumir_erro = True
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

    aud_academia = parametros.get("aud_academia") or ""
    aud_categoria = parametros.get("aud_categoria") or ""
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
    return contexto, consumir_erro


def _reauth_dono(usuario, dados_post, ip, area):
    """Senha atual + rate limit para mexer no 2FA (M04).

    Retorna mensagem de erro ou None. Falha conta no mesmo
    rate limit distribuido do login, em area propria.
    """
    if autenticacao.login_bloqueado(ip, usuario.username, area=area):
        return autenticacao.LOGIN_BLOQUEIO
    conta = autenticacao.buscar_usuario(usuario.username)
    if not conta or not autenticacao.senha_confere_e_migra(
            conta, dados_post.get("password") or ""):
        autenticacao.login_registrar_falha(
            ip, usuario.username, area=area)
        return "Senha atual inválida."
    autenticacao.login_limpar_falhas(ip, usuario.username, area=area)
    return None


def dois_fatores_dono(usuario, dados_post, ip):
    """Ativar/confirmar/desativar o 2FA da conta do dono (B07).

    Ativacao mostra QR e segredo uma unica vez e so liga depois
    da confirmacao por codigo; os codigos de recuperacao tambem
    aparecem uma unica vez (no banco, so hash). Desativar exige
    senha atual + codigo valido. Sem a chave de cifra no
    ambiente ou sem a tabela da migration 0007, nada grava e a
    tela diz o motivo.
    """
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
    if dados_post is None:
        return Resultado(dados={"contexto": contexto})
    if not tabela_existe:
        contexto["erro"] = (
            "A tabela de dois fatores ainda não foi aplicada "
            "(migration 0007). Nada foi gravado.")
        return Resultado(dados={"contexto": contexto})
    acao = dados_post.get("acao") or ""

    if acao == "iniciar":
        erro = _reauth_dono(usuario, dados_post, ip, "dono-2fa-ativar")
        if erro:
            contexto["erro"] = erro
            return Resultado(dados={"contexto": contexto})
        if contexto["ativo"]:
            contexto["erro"] = "Os dois fatores já estão ativos."
            return Resultado(dados={"contexto": contexto})
        if not dois_fatores.chave_configurada():
            contexto["erro"] = (
                "Defina ERP_2FA_ENCRYPTION_KEY no .env e reinicie "
                "o servidor para ativar os dois fatores.")
            return Resultado(dados={"contexto": contexto})
        segredo = dois_fatores.gerar_segredo()
        codigos = dois_fatores.gerar_codigos_recuperacao()
        defaults = {
            "segredo_cifrado":
                dois_fatores.cifrar_segredo(segredo),
            "ativo": False,
            "codigos_recuperacao": [
                dois_fatores.hash_codigo_recuperacao(codigo)
                for codigo in codigos],
            "ativado_em": None,
        }
        if _coluna_passo_totp():
            defaults["ultimo_passo_totp"] = None
        DoisFatoresDono.objects.using(_alias()).update_or_create(
            usuario_id=usuario.pk, defaults=defaults)
        _auditar(ip, usuario, "dois_fatores_iniciado")
        contexto.update({
            "pendente": True,
            "segredo": segredo,
            "qr": dois_fatores.qr_svg_data_uri(
                usuario.username, segredo),
            "codigos_recuperacao": codigos,
        })
        return Resultado(dados={"contexto": contexto})

    if acao == "confirmar":
        erro = _reauth_dono(usuario, dados_post, ip, "dono-2fa-ativar")
        if erro:
            contexto["erro"] = erro
            return Resultado(dados={"contexto": contexto})
        codigo = dados_post.get("codigo") or ""
        if registro is None or registro.ativo:
            contexto["erro"] = "Nenhuma ativação pendente."
            return Resultado(dados={"contexto": contexto})
        try:
            segredo = dois_fatores.decifrar_segredo(
                registro.segredo_cifrado)
        except Exception:
            segredo = ""
        passo = dois_fatores.passo_do_codigo(segredo, codigo)
        if passo is None or not _consumir_passo_totp(registro, passo):
            autenticacao.login_registrar_falha(
                ip, usuario.username, area="dono-2fa-ativar")
            contexto["erro"] = (
                "Código inválido. Confira o aplicativo "
                "autenticador e tente de novo.")
            return Resultado(dados={"contexto": contexto})
        registro.ativo = True
        registro.ativado_em = timezone.now()
        registro.save(update_fields=[
            "ativo", "ativado_em", "atualizado_em"])
        _auditar(ip, usuario, "dois_fatores_ativado")
        return Resultado(
            mensagem="Dois fatores ativados para a conta do dono.",
            dados={"redirect": "dono_dois_fatores"})

    if acao == "desativar":
        password = dados_post.get("password") or ""
        codigo = dados_post.get("codigo") or ""
        conta = autenticacao.buscar_usuario(usuario.username)
        if registro is None or not registro.ativo:
            contexto["erro"] = "Os dois fatores não estão ativos."
            return Resultado(dados={"contexto": contexto})
        if not conta or not autenticacao.senha_confere_e_migra(
                conta, password):
            contexto["erro"] = "Senha atual inválida."
            return Resultado(dados={"contexto": contexto})
        if not _codigo_dois_fatores_confere(registro, codigo):
            contexto["erro"] = "Código inválido."
            return Resultado(dados={"contexto": contexto})
        registro.delete()
        _auditar(ip, usuario, "dois_fatores_desativado")
        return Resultado(
            mensagem="Dois fatores desativados para a conta do dono.",
            dados={"redirect": "dono_dois_fatores"})

    contexto["erro"] = "Ação desconhecida."
    return Resultado(dados={"contexto": contexto})
