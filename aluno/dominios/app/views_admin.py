"""API do app WayGym para o admin da academia.

Mesmas regras do web, sem sessao de navegador e sem
impersonacao: o admin gerencia aluno/instrutor/plano/agenda
da propria academia a partir da area dele (modal no app),
reaproveitando os servicos da dashboard web, que conferem
tenant, limite do plano, somente-leitura do trial vencido e
notificacoes no servidor. O dono da plataforma nao entra:
login dele e separado e o papel do token e 'admin' da
academia vinculada (ou o admin legado sem tenant).

Uma chamada de abertura (inicio) alimenta as cinco abas da
previa aprovada (Inicio, Alunos, Financeiro, Agenda, Mais);
cada acao devolve a mensagem do servico e o app recarrega.
Segredo de gateway nunca sai daqui: o Financeiro do app
mostra os mesmos campos da tela web (gateway, credenciais
como campo vazio para colar/trocar, metodos, banco direto
e URL do webhook; sem Ambiente, o servidor decide pelo
ERP_AMBIENTE), salva pelo
mesmo servico e dispara a cobranca. Importacao abre o
gerenciador de arquivos do celular e confere/confirma pelo
mesmo servico da tela web, sem gravar antes da confirmacao.
"""

import logging

from django.conf import settings
from django.http import HttpResponse

from ..academia import servicos as academia_servicos
from ..acesso import servicos as acesso_servicos
from ..academia import servicos_importacao
from ..contas import servicos as contas_servicos
from ..core import base, imagens, servicos_notificacoes
from ..core.base import formatar_brl, limpar_none
from ..core.servicos import ErroDominio
from ..pagamentos import gateway as gateway_mod
from ..pagamentos import servicos_metodos
from .views import (
    _academia, _com_admin, _contexto_admin, _corpo, _erro,
    _metodo, _notificacoes_json, _push_aparelho, _resposta,
    _serializar,
)

logger = logging.getLogger(__name__)


def _foto_admin_url(claims):
    academia_id = claims.get("academia_id")
    if academia_id:
        meta = imagens.metadado(
            academia_id, imagens.TIPO_POR_PAPEL["admin"],
            claims["sub"])
        if meta:
            versao = (meta.get("hash_sha256") or "")[:12]
            return f"/api/app/v1/admin/eu/foto/?v={versao}"
    return ""


def _usuario_admin(claims):
    """Conta logada (auth_user) ou None; nunca derruba a tela."""
    try:
        from django.contrib.auth import get_user_model
        return get_user_model().objects.using(
            gateway_mod._alias()).filter(
                pk=claims.get("sub")).first()
    except Exception:
        logger.exception("Conta do admin ilegivel no app")
        return None


def _admin_json(claims):
    academia = _academia(claims.get("academia_id"))
    usuario = _usuario_admin(claims)
    vinculo_desde = None
    if claims.get("academia_id"):
        try:
            from ...models_plataforma import VinculoAcademia
            from ..contas import convites
            vinculo = VinculoAcademia.ativo_do_usuario(
                claims.get("sub"), papel="admin",
                using=convites.alias())
            vinculo_desde = getattr(vinculo, "criado_em", None)
        except Exception:
            logger.exception("Vinculo do admin ilegivel no app")
    nome_conta = ""
    if usuario is not None:
        nome_conta = " ".join(
            parte for parte in (
                getattr(usuario, "first_name", ""),
                getattr(usuario, "last_name", "")) if parte).strip()
    return _serializar({
        "nome": claims.get("nome") or nome_conta or "",
        "usuario": getattr(usuario, "username", "") or "",
        "email": (getattr(usuario, "email", "")
                  or getattr(academia, "email_responsavel", "")
                  or ""),
        "telefone": getattr(academia, "telefone", "") or "",
        "papel_label": "Administrador da academia",
        "admin_desde": vinculo_desde or getattr(
            usuario, "date_joined", None),
        "academia_nome": claims.get("academia_nome")
        or getattr(academia, "nome", "") or "",
        "foto_url": _foto_admin_url(claims),
        "somente_leitura": bool(
            getattr(academia, "somente_leitura", False)),
        "plano_saas": getattr(academia, "plano_saas", "") or "",
        "status_academia": getattr(academia, "status", "") or "",
        "status_academia_label": (
            academia.status_efetivo_rotulo
            if academia is not None else ""),
    })


def _aluno_json(aluno, mapa_planos):
    foto = limpar_none(aluno.get("foto_url"))
    cod_plano = aluno.get("Cod_plano")
    return _serializar({
        "cod_aluno": aluno.get("cod_aluno"),
        "nome": limpar_none(aluno.get("nome")),
        "sobrenome": limpar_none(aluno.get("sobrenome")),
        "nome_completo": aluno.get("nome_completo") or "",
        "email": limpar_none(aluno.get("email")),
        "telefone": limpar_none(aluno.get("telefone")),
        "documento": limpar_none(aluno.get("documento")),
        "status": aluno.get("status") or "",
        "Cod_instrutor": aluno.get("Cod_instrutor"),
        "nome_instrutor": aluno.get("nome_instrutor") or "",
        "Cod_plano": cod_plano,
        "plano_nome": mapa_planos.get(cod_plano)
        or mapa_planos.get(str(cod_plano)) or "",
        "dia_vencimento": aluno.get("dia_vencimento"),
        "dia_vencimento_efetivo": aluno.get(
            "dia_vencimento_efetivo"),
        "data_nascimento": aluno.get("data_nascimento"),
        "sexo": limpar_none(aluno.get("sexo")),
        "foto_url": foto if foto.startswith(
            ("https://", "/")) else "",
        "convite_status": aluno.get("convite_status") or "",
    })


def _instrutor_json(instrutor):
    foto = limpar_none(instrutor.get("foto_url"))
    status = instrutor.get("status")
    return _serializar({
        "cod_instrutor": instrutor.get("cod_instrutor"),
        "nome": limpar_none(instrutor.get("nome")),
        "sobrenome": limpar_none(instrutor.get("sobrenome")),
        "nome_completo": instrutor.get("nome_completo") or "",
        "email": limpar_none(instrutor.get("email")),
        "telefone": limpar_none(instrutor.get("telefone")),
        "num_confef": limpar_none(instrutor.get("num_confef")),
        "funcao": limpar_none(instrutor.get("funcao")),
        # True/False/None: desconhecido nunca vira ativo.
        "status": status if isinstance(status, bool) else None,
        "total_alunos": instrutor.get("total_alunos", 0),
        "total_avaliacoes": instrutor.get("total_avaliacoes", 0),
        "foto_url": foto if foto.startswith(
            ("https://", "/")) else "",
        "convite_status": instrutor.get("convite_status") or "",
    })


def _plano_json(plano):
    return _serializar({
        "id": plano.get("id"),
        "nome": limpar_none(plano.get("nome")),
        "valor_mensal": plano.get("valor_mensal"),
        "valor_mensal_fmt": formatar_brl(
            plano.get("valor_mensal") or 0),
        "matricula": plano.get("matricula"),
        "matricula_fmt": formatar_brl(plano.get("matricula") or 0),
    })


def _aula_json(detalhe, bruta):
    return _serializar({
        "id": detalhe.get("id"),
        "nome": detalhe.get("nome") or "",
        "email": detalhe.get("email") or "",
        "telefone": detalhe.get("telefone") or "",
        "tipo_label": detalhe.get("tipo_label") or "",
        "data_aula": (bruta or {}).get("data_aula"),
        "data_br": detalhe.get("data_br") or "",
        "hora_curta": detalhe.get("hora_curta") or "",
        "objetivo": detalhe.get("objetivo") or "",
        "observacoes": detalhe.get("observacoes") or "",
        "status_key": detalhe.get("status_key") or "agendada",
        "status_label": detalhe.get("status_label") or "",
        "nome_instrutor": detalhe.get("nome_instrutor") or "",
        "cod_instrutor": detalhe.get("cod_instrutor"),
        "cod_plano_interesse": detalhe.get("cod_plano_interesse"),
        "plano_nome": detalhe.get("plano_nome") or "",
        "cod_aluno_convertido": detalhe.get(
            "cod_aluno_convertido"),
        "pode_converter": bool(detalhe.get("pode_converter")),
    })


def _pagamento_json(pagamento, mapa_alunos):
    # A tabela pagamentos guarda o aluno em aluno_id/aluno e
    # nao tem metodo: a tela do app espera aluno_nome/metodo.
    # Sem aluno_nome o Avatar quebrava e o app fechava ao
    # abrir o Financeiro com pagamento recente na lista.
    cod_aluno = (pagamento.get("aluno_id")
                 or pagamento.get("cod_aluno")
                 or pagamento.get("aluno"))
    return _serializar({
        "id": pagamento.get("id"),
        "cod_aluno": cod_aluno,
        "aluno_nome": (
            mapa_alunos.get(cod_aluno)
            or mapa_alunos.get(str(cod_aluno))
            or limpar_none(pagamento.get("aluno_nome"))
            or "Aluno"),
        "metodo": limpar_none(pagamento.get("metodo")) or "",
        "valor": pagamento.get("valor"),
        "valor_fmt": formatar_brl(pagamento.get("valor") or 0),
        "status": limpar_none(pagamento.get("status")),
        "criado_em": pagamento.get("criado_em")
        or pagamento.get("data_pagamento"),
    })


def _recorrencia_json(assinatura, mapa_alunos):
    rotulo_status = getattr(
        assinatura, "get_status_display", None)
    return _serializar({
        "id": assinatura.pk,
        "assinatura_id": assinatura.pk,
        "status_label": (
            rotulo_status() if callable(rotulo_status)
            else assinatura.status),
        "cod_aluno": assinatura.cod_aluno,
        "aluno_nome": mapa_alunos.get(assinatura.cod_aluno)
        or mapa_alunos.get(str(assinatura.cod_aluno)) or "",
        "metodo": assinatura.metodo,
        "status": assinatura.status,
        "valor": assinatura.valor,
        "valor_fmt": formatar_brl(assinatura.valor),
        "proxima_cobranca": assinatura.proxima_cobranca,
        "dia_vencimento": assinatura.dia_vencimento,
    })


def _financeiro_json(claims, request, mapa_alunos):
    """Gateway/metodos/recorrencias, sem nenhum segredo."""
    academia_id = claims.get("academia_id")
    if not academia_id:
        return None
    base_url = (settings.ERP_BASE_URL or "").rstrip("/") or \
        request.build_absolute_uri("/").rstrip("/")
    try:
        resumo = gateway_mod.resumo_para_admin(
            academia_id, base_url)
    except Exception:
        logger.exception("Resumo financeiro ilegivel no app")
        return None
    inadimplencia = servicos_metodos.inadimplencia(academia_id)
    gateway_atual = resumo.get("gateway") or ""
    gateway_rotulo = next(
        (g.get("rotulo") for g in resumo.get("gateways") or []
         if g.get("nome") == gateway_atual and g.get("rotulo")),
        gateway_atual)
    oauth = resumo.get("oauth") or {}
    return {
        "gateway": gateway_atual,
        "gateway_rotulo": gateway_rotulo,
        "ambiente": resumo.get("ambiente") or "",
        "configurado": bool(resumo.get("configurado")),
        # Campos da tela web do Financeiro, sem valor de
        # segredo: credencial salva vira so o aviso de que ja
        # existe; colar outra troca, vazio mantem.
        "token_configurado": bool(resumo.get("configurado")),
        "assinatura_webhook_configurada": bool(
            resumo.get("webhook_configurado")),
        "public_key": resumo.get("public_key") or "",
        "chave_pix": resumo.get("chave_pix") or "",
        "nome_recebedor": resumo.get("nome_recebedor") or "",
        "cidade_recebedor": resumo.get("cidade_recebedor") or "",
        "pix_automatico_psp_url": resumo.get(
            "pix_automatico_psp_url") or "",
        "pix_automatico_chave": resumo.get(
            "pix_automatico_chave") or "",
        "pix_automatico_configurado": bool(
            resumo.get("pix_automatico_configurado")),
        "oauth_conectado": bool(oauth.get("conectado")),
        "oauth_disponivel": bool(oauth.get("disponivel")),
        "urls_webhook": [{
            "nome": item.get("nome") or "",
            "rotulo": item.get("rotulo") or "",
            "atual": bool(item.get("atual")),
            "url": item.get("url") or "",
        } for item in resumo.get("urls_webhook") or []],
        "metodos": [{
            "nome": metodo.get("nome") or "",
            "rotulo": metodo.get("rotulo") or "",
            "descricao": metodo.get("descricao") or "",
            "ativo": bool(metodo.get("ativo")),
        } for metodo in resumo.get("metodos") or []],
        "recorrencias": [
            _recorrencia_json(assinatura, mapa_alunos)
            for assinatura in servicos_metodos
            .assinaturas_automaticas(academia_id)],
        "inadimplencia": {
            "cobrancas": [_serializar({
                "id": cobranca.pk,
                "cod_aluno": cobranca.cod_aluno,
                "aluno_nome": mapa_alunos.get(cobranca.cod_aluno)
                or mapa_alunos.get(str(cobranca.cod_aluno)) or "",
                "metodo": cobranca.metodo,
                "valor": cobranca.valor,
                "valor_fmt": formatar_brl(cobranca.valor),
                "vencimento": cobranca.vencimento,
            }) for cobranca in inadimplencia.get("cobrancas") or []],
            "assinaturas": [
                _recorrencia_json(assinatura, mapa_alunos)
                for assinatura in
                inadimplencia.get("assinaturas") or []],
        },
    }


def _acesso_json(claims, request):
    """Acesso/catraca da academia (aba Mais): mesmo resumo da
    tela web, sem a chave do conector (ela so aparece ao gerar)."""
    academia_id = claims.get("academia_id")
    if not academia_id:
        return None
    base = (settings.ERP_BASE_URL or "").rstrip("/") or \
        request.build_absolute_uri("/").rstrip("/")
    resumo = acesso_servicos.resumo_para_admin(academia_id, base)
    ultimos = resumo.pop("ultimos_acessos", [])
    resumo["ultimos_acessos"] = [_serializar({
        "id": acesso.pk, "nome": acesso.nome,
        "identificador": acesso.identificador,
        "direcao": acesso.direcao, "liberado": acesso.liberado,
        "motivo": acesso.motivo, "criado_em": acesso.criado_em,
    }) for acesso in ultimos]
    return _serializar(resumo)


def _assinatura_json(claims):
    """Assinatura WayGym da academia (aba Mais), so leitura."""
    academia = _academia(claims.get("academia_id"))
    if academia is None:
        return None
    try:
        from ..plataforma import cobranca_saas
        resumo = cobranca_saas.resumo(academia)
    except Exception:
        logger.exception("Assinatura SaaS ilegivel no app")
        return None
    assinatura = resumo.get("assinatura")
    pendente = resumo.get("pendente")
    # "Teste gratis ate" so em trial; contrato pago e "valido
    # ate" o fim do periodo pago (periodo_termina_em). Ler o
    # campo certo: periodo_fim nao existe no modelo e fazia a
    # tela cair sempre no rotulo de trial.
    periodo_fim = getattr(assinatura, "periodo_termina_em", None)
    em_trial = (
        getattr(academia, "status", "") == "trial"
        and periodo_fim is None)
    if em_trial:
        rotulo_validade = "teste grátis até"
        validade_em = getattr(academia, "trial_termina_em", None)
    elif periodo_fim is not None:
        rotulo_validade = "válido até"
        validade_em = periodo_fim
    else:
        rotulo_validade = "vencimento em"
        validade_em = getattr(academia, "trial_termina_em", None)
    return _serializar({
        "disponivel": bool(resumo.get("disponivel")),
        "plano_saas": getattr(assinatura, "plano_saas", "")
        or getattr(academia, "plano_saas", "") or "",
        "status": getattr(assinatura, "status", "") or "",
        "valor_mensal": resumo.get("valor_mensal_inicial"),
        "valor_mensal_fmt": formatar_brl(
            resumo.get("valor_mensal_inicial") or 0),
        "dia_vencimento": getattr(
            assinatura, "dia_vencimento", None),
        "periodo_fim": periodo_fim,
        "em_trial": em_trial,
        "rotulo_validade": rotulo_validade,
        "validade_em": validade_em,
        "trial_termina_em": getattr(
            academia, "trial_termina_em", None),
        "capacidade_alunos": getattr(
            academia, "limite_alunos_ativos", None),
        "cobranca_pendente": {
            "id": pendente.pk,
            "valor": pendente.valor,
            "valor_fmt": formatar_brl(pendente.valor),
            "vencimento": getattr(pendente, "vencimento", None),
        } if pendente is not None else None,
    })


@_com_admin
def inicio(request, claims):
    """Abertura do app do admin numa chamada so (5 abas)."""
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    erros, tela = academia_servicos.dados_dashboard()
    notificacoes = servicos_notificacoes.listar(
        base.supabase, "admin", None, 0)
    planos = tela.get("planos") or []
    mapa_planos = {}
    for plano in planos:
        if isinstance(plano, dict) and plano.get("id") is not None:
            mapa_planos[plano["id"]] = limpar_none(plano.get("nome"))
            mapa_planos[str(plano["id"])] = mapa_planos[plano["id"]]
    alunos = [
        _aluno_json(aluno, mapa_planos)
        for aluno in tela.get("alunos") or []]
    mapa_alunos = {
        aluno["cod_aluno"]: aluno["nome_completo"]
        for aluno in alunos if aluno.get("cod_aluno") is not None}
    mapa_alunos.update({
        str(cod): nome for cod, nome in list(mapa_alunos.items())})
    brutas = {
        aula.get("id"): aula
        for aula in tela.get("aulas_experimentais") or []
        if isinstance(aula, dict)}
    return _resposta({
        "papel": "admin",
        "admin": _admin_json(claims),
        "kpis": {
            "alunos_ativos": tela.get("total_ativos", 0),
            "total_alunos": tela.get("total_alunos", 0),
            "total_inativos": tela.get("total_inativos", 0),
            "instrutores": tela.get("total_instrutores", 0),
            "faturamento_aprovado": _serializar(
                tela.get("faturamento_aprovado")),
            "faturamento_aprovado_fmt": formatar_brl(
                tela.get("faturamento_aprovado") or 0),
            "qtd_aprovados": tela.get("qtd_aprovados", 0),
            "mensalidades_pendentes": _serializar(
                tela.get("faturamento_pendente")),
            "mensalidades_pendentes_fmt": formatar_brl(
                tela.get("faturamento_pendente") or 0),
            "qtd_pendentes": tela.get("qtd_pendentes", 0),
            "kpi_aulas": _serializar(tela.get("kpi_aulas") or {}),
            "kpi_validade": _serializar(
                tela.get("kpi_validade") or {}),
            "notificacoes_nao_lidas": notificacoes.get(
                "nao_lidas", 0),
        },
        "alunos": alunos,
        "instrutores": [
            _instrutor_json(instrutor)
            for instrutor in tela.get("instrutores") or []],
        "planos": [_plano_json(plano) for plano in planos
                   if isinstance(plano, dict)],
        "agenda": [
            _aula_json(detalhe, brutas.get(detalhe.get("id")))
            for detalhe in
            tela.get("aulas_experimentais_detalhes") or []],
        "agenda_disponivel": bool(tela.get("agenda_disponivel")),
        "pagamentos_recentes": [
            _pagamento_json(pagamento, mapa_alunos)
            for pagamento in
            (tela.get("pagamentos_recentes") or [])[:20]
            if isinstance(pagamento, dict)],
        "financeiro": _financeiro_json(claims, request, mapa_alunos),
        "acesso": _acesso_json(claims, request),
        "assinatura": _assinatura_json(claims),
        "vencimento_padrao_dia": tela.get("vencimento_padrao_dia"),
        "notificacoes": _notificacoes_json(notificacoes),
        "graficos": _serializar(tela.get("graficos") or {}),
        "erros": erros or [],
    })


@_com_admin
def eu(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    return _resposta({
        "papel": "admin",
        "admin": _admin_json(claims),
    })


def _formulario(dados, campos):
    """Corpo JSON no formato do formulario web (texto)."""
    formulario = {}
    for campo in campos:
        valor = dados.get(campo)
        if valor is None:
            formulario[campo] = ""
        elif isinstance(valor, bool):
            formulario[campo] = "true" if valor else "false"
        else:
            formulario[campo] = str(valor)
    return formulario


def _acao(request, claims, executar):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    resultado = executar(_contexto_admin(claims, request), dados)
    # So o que a tela usa: nivel/convite/aviso de e-mail. O
    # resto do Resultado e interno do servico.
    dados_resultado = {
        chave: _serializar(valor)
        for chave, valor in (resultado.dados or {}).items()
        if chave in ("nivel", "convite", "aviso_email")}
    return _resposta({
        "ok": True,
        "mensagem": resultado.mensagem or "Pronto.",
        "dados": dados_resultado,
    })


def _revogar_se_mudou(claims):
    def revogar(papel, codigo, antes, dados):
        contas_servicos.revogar_convite_se_mudou(
            claims.get("academia_id"), claims.get("sub"), "",
            papel, codigo, antes, dados)
    return revogar


def _revogar_convite(claims):
    def revogar(papel, codigo):
        contas_servicos.revogar_convite_primeiro_acesso(
            claims.get("academia_id"), claims.get("sub"), "",
            papel, codigo)
    return revogar


_CAMPOS_ALUNO = (
    "nome", "sobrenome", "cpf", "email", "telefone",
    "Cod_instrutor", "status", "data_nascimento", "sexo",
    "plano", "dia_vencimento", "observacoes", "motivo_status",
)
_CAMPOS_INSTRUTOR = (
    "nome", "sobrenome", "num_confef", "telefone", "email",
    "funcao", "status", "motivo_status",
)


@_com_admin
def cadastrar_aluno(request, claims):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.cadastrar_aluno(
                     contexto, _formulario(dados, _CAMPOS_ALUNO)))


@_com_admin
def editar_aluno(request, claims, cod_aluno):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.editar_aluno(
                     contexto, cod_aluno,
                     _formulario(dados, _CAMPOS_ALUNO),
                     True, False, _revogar_se_mudou(claims)))


@_com_admin
def excluir_aluno(request, claims, cod_aluno):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.excluir_aluno(
                     contexto, cod_aluno, _revogar_convite(claims)))


@_com_admin
def cadastrar_instrutor(request, claims):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.cadastrar_instrutor(
                     contexto,
                     _formulario(dados, _CAMPOS_INSTRUTOR)))


@_com_admin
def editar_instrutor(request, claims, cod_instrutor):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.editar_instrutor(
                     contexto, cod_instrutor,
                     _formulario(dados, _CAMPOS_INSTRUTOR),
                     _revogar_se_mudou(claims)))


@_com_admin
def excluir_instrutor(request, claims, cod_instrutor):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.excluir_instrutor(
                     contexto, cod_instrutor,
                     _revogar_convite(claims)))


@_com_admin
def gerenciar_plano(request, claims):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.gerenciar_plano(
                     contexto, _formulario(
                         dados, ("plano_id", "nome", "valor_mensal",
                                 "matricula"))))


@_com_admin
def agendar_aula(request, claims):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.agendar_aula_experimental(
                     contexto, _formulario(dados, (
                         "nome", "telefone", "email", "tipo",
                         "cod_instrutor", "cod_plano_interesse",
                         "data_aula", "hora_aula", "objetivo",
                         "observacoes"))))


@_com_admin
def presenca_aula(request, claims, aula_id):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.registrar_presenca_aula(
                     contexto, aula_id, dados.get("resultado")))


@_com_admin
def converter_aula(request, claims, aula_id):
    return _acao(request, claims, lambda contexto, dados:
                 academia_servicos.converter_aula_em_aluno(
                     contexto, aula_id,
                     _formulario(dados, _CAMPOS_ALUNO + ("objetivo",))))


@_com_admin
def reenviar_convite(request, claims, papel, codigo):
    if papel not in ("aluno", "instrutor"):
        return _erro("Convite não encontrado.", status=404)
    return _acao(request, claims, lambda contexto, dados:
                 contas_servicos.enviar_convite_primeiro_acesso(
                     contexto, papel, codigo, dados.get("email"),
                     request.build_absolute_uri("/").rstrip("/")))


@_com_admin
def disparar_cobrancas(request, claims):
    """Botao Cobrar agora: mesmo ciclo do Financeiro web."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    academia_id = claims.get("academia_id")
    if not academia_id:
        return _erro(
            "Financeiro disponível só para academia vinculada.",
            status=403)
    contexto = _contexto_admin(claims, request)
    contexto.exigir_escrita()
    resultado = servicos_metodos.disparar_cobrancas_automaticas(
        academia_id)
    mensagem = (
        "Cobrança automática disparada: "
        f"{resultado['pix_enviadas']} cobrança(s) Pix "
        "Automático enviada(s), "
        f"{resultado.get('cartao_cobradas', 0)} cobrança(s) de "
        "cartão feita(s) agora"
        + (f", {resultado['cartao_recusadas']} recusada(s)"
           if resultado.get("cartao_recusadas") else "")
        + f" e {resultado['assinaturas_atualizadas']} "
        "assinatura(s) sincronizada(s) com o provedor. "
        "A baixa aparece aqui e no histórico do aluno.")
    return _resposta({
        "ok": True,
        "mensagem": mensagem,
        "resultado": _serializar(resultado),
    })


@_com_admin
def testar_conexao_gateway(request, claims):
    """Testar conexao do modal Financeiro - gateway (aba Mais):
    mesma prova do Financeiro web, sem cobrar nada."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    academia_id = claims.get("academia_id")
    if not academia_id:
        return _erro(
            "Financeiro disponível só para academia vinculada.",
            status=403)
    try:
        mensagem = gateway_mod.testar_conexao(academia_id)
    except ErroDominio as erro:
        return _erro(str(erro), status=erro.status)
    return _resposta({"ok": True, "mensagem": mensagem})


@_com_admin
def salvar_gateway(request, claims):
    """Salvar financeiro do modal: mesmo servico da tela web.

    Segredo vazio mantem o atual; colado, troca. Metodo so
    vale com a conta conectada, como no web.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    academia = _academia(claims.get("academia_id"))
    if academia is None:
        return _erro(
            "Financeiro disponível só para academia vinculada.",
            status=403)
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    _contexto_admin(claims, request).exigir_escrita()
    campos = (
        "gateway", "public_key", "access_token",
        "webhook_secret", "chave_pix", "nome_recebedor",
        "cidade_recebedor")
    formulario = {
        campo: str(dados.get(campo) or "") for campo in campos}
    for nome, _rotulo, _ok, _descricao in gateway_mod.METODOS:
        formulario[nome] = bool(dados.get(nome))
    try:
        gateway_mod.salvar_configuracao(
            academia, formulario, _usuario_admin(claims))
    except ErroDominio as erro:
        return _erro(str(erro), status=erro.status)
    except Exception:
        logger.exception("Salvar gateway do app falhou")
        return _erro(
            "Não foi possível salvar agora. Nada foi salvo "
            "pela metade; tente de novo.", status=500)
    return _resposta({
        "ok": True,
        "mensagem": "Configuração financeira salva. Toque em "
                    "Testar conexão para provar a conta, sem "
                    "cobrar nada.",
    })


def _importacao(request, claims, acao):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    academia = _academia(claims.get("academia_id"))
    if academia is None:
        return _erro(
            "Importação disponível só para academia vinculada.",
            status=403)
    contexto = _contexto_admin(claims, request)
    if acao == "previa":
        arquivo = request.FILES.get("planilha")
        if arquivo is None:
            return _erro(
                "Escolha o arquivo da planilha para conferir.")
        dados_post = {}
    else:
        arquivo = None
        try:
            dados_post = _corpo(request)
        except ValueError:
            return _erro("Dados inválidos.")
    try:
        resultado = servicos_importacao.acao_importacao(
            contexto, academia, acao, dados_post, arquivo,
            _usuario_admin(claims))
    except ErroDominio as erro:
        return _erro(str(erro), status=erro.status)
    if acao == "previa":
        previa = resultado.dados.get("previa") or {}
        return _resposta({
            "ok": True,
            "mensagem": "Prévia pronta: nada foi gravado ainda.",
            "token_previa": resultado.dados.get(
                "token_previa") or "",
            "previa": _serializar({
                "resumo": previa.get("resumo") or {},
                "erros": (previa.get("erros") or [])[:50],
                "pendencias": (previa.get("pendencias") or [])[:50],
            }),
        })
    return _resposta({
        "ok": True,
        "mensagem": resultado.mensagem or "Importação concluída.",
    })


@_com_admin
def salvar_acesso(request, claims):
    """Salvar acesso do modal (aba Mais): mesmo servico do web.

    A chave nova volta uma unica vez na resposta para o admin
    colar no conector; depois so o hash fica no servidor.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    academia = _academia(claims.get("academia_id"))
    if academia is None:
        return _erro(
            "Acesso disponível só para academia vinculada.",
            status=403)
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    _contexto_admin(claims, request).exigir_escrita()
    formulario = {
        "ativo": bool(dados.get("ativo")),
        "modo": str(dados.get("modo") or "rede"),
        "catraca_host": str(dados.get("catraca_host") or ""),
        "catraca_porta": str(dados.get("catraca_porta") or ""),
        "rele_pulso_ms": str(dados.get("rele_pulso_ms") or "500"),
        "rele_canal": str(dados.get("rele_canal") or "1"),
        "sincronizacao_url": str(
            dados.get("sincronizacao_url") or ""),
        "bloquear_inadimplente": bool(
            dados.get("bloquear_inadimplente")),
        "carencia_dias": str(dados.get("carencia_dias") or "5"),
        "permitir_experimental": bool(
            dados.get("permitir_experimental")),
        "anti_passback": bool(dados.get("anti_passback")),
        "offline": str(dados.get("offline") or "ultima_lista"),
        "gerar_chave": bool(dados.get("gerar_chave")),
    }
    try:
        chave_nova = acesso_servicos.salvar_configuracao(
            academia, formulario, _usuario_admin(claims))
    except ErroDominio as erro:
        return _erro(str(erro), status=erro.status)
    return _resposta({
        "ok": True,
        "mensagem": "Configuração de acesso salva.",
        "chave_nova": chave_nova,
    })


@_com_admin
def simular_acesso(request, claims):
    """Simular passagem do modal Acesso, com as regras salvas."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    academia_id = claims.get("academia_id")
    if not academia_id:
        return _erro(
            "Acesso disponível só para academia vinculada.",
            status=403)
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    config = acesso_servicos.configuracao(academia_id)
    if config is None:
        return _erro(
            "Salve o acesso primeiro para simular uma passagem.")
    resultado = acesso_servicos.decidir(
        config, dados.get("identificador", ""),
        direcao=dados.get("direcao", "entrada"),
        metodo="simulador", origem="simulador")
    return _resposta({"ok": True, **resultado})


@_com_admin
def importacao_previa(request, claims):
    """Arquivo escolhido no celular: previa, nada gravado."""
    return _importacao(request, claims, "previa")


@_com_admin
def importacao_confirmar(request, claims):
    """Confirmacao da previa conferida: grava em lote."""
    return _importacao(request, claims, "confirmar")


@_com_admin
def notificacoes(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    try:
        desde = int(request.GET.get("desde") or 0)
    except (TypeError, ValueError):
        desde = 0
    desde = min(max(desde, 0), 10 ** 18)
    dados = servicos_notificacoes.listar(
        base.supabase, "admin", None, desde)
    return _resposta(_notificacoes_json(dados, desde))


@_com_admin
def notificacoes_lidas(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    return _resposta(servicos_notificacoes.marcar_lidas(
        base.supabase, "admin", None, dados))


@_com_admin
def push_aparelho(request, claims):
    return _push_aparelho(request, claims, "admin")


@_com_admin
def eu_foto(request, claims):
    """Foto do proprio admin: ver (GET) e trocar (POST)."""
    academia_id = claims.get("academia_id")
    tipo = imagens.TIPO_POR_PAPEL["admin"]
    if request.method == "GET":
        achado = imagens.bytes_imagem(
            academia_id, tipo, claims["sub"])
        if not achado:
            return _erro("Sem foto de perfil.", status=404)
        dados_bytes, mime, hash_sha256 = achado
        resposta = HttpResponse(dados_bytes, content_type=mime)
        resposta["ETag"] = f'"{hash_sha256}"'
        resposta["Cache-Control"] = "private, max-age=3600"
        resposta["X-Content-Type-Options"] = "nosniff"
        return resposta
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    if not academia_id:
        return _erro(
            "Foto de perfil é da academia vinculada.",
            status=403)
    try:
        processada = imagens.processar_foto(request.FILES.get("foto"))
        registro = imagens.salvar(
            academia_id, tipo, claims["sub"], processada)
    except imagens.ErroImagem as erro:
        return _erro(str(erro), status=400)
    versao = (registro.hash_sha256 or "")[:12]
    return _resposta({
        "ok": True, "mensagem": "Foto de perfil atualizada.",
        "foto_url": f"/api/app/v1/admin/eu/foto/?v={versao}",
    })


@_com_admin
def eu_foto_remover(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        removida = imagens.remover(
            claims.get("academia_id"),
            imagens.TIPO_POR_PAPEL["admin"], claims["sub"])
    except imagens.ErroImagem as erro:
        return _erro(str(erro), status=400)
    return _resposta({
        "ok": True, "removida": bool(removida),
        "mensagem": ("Foto de perfil removida." if removida
                     else "Você não tinha foto de perfil."),
        "foto_url": "",
    })
