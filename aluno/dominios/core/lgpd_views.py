"""Telas LGPD e saude do sistema, visao HTTP fina (Fase 6).

Privacidade/termos sao publicos. Meus dados e do titular
(aluno/instrutor) e do admin para a academia dele; o dono da
plataforma nao entra em dado de aluno por aqui.
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import DatabaseError, connections
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ...models_espelho import AlunoEspelho, InstrutorEspelho
from ...models_plataforma import (
    Academia,
    SolicitacaoTitular,
    VinculoAcademia,
)
from . import base, imagens, lgpd


def _contexto_legal():
    return {
        "contato_privacidade": lgpd.contato_privacidade(),
        "controlador_nome": lgpd.controlador_nome(),
        "versao_textos": lgpd.versao_textos(),
    }


@require_GET
def privacidade(request):
    return render(request, "lgpd/privacidade.html",
                  _contexto_legal())


@require_GET
def termos(request):
    return render(request, "lgpd/termos.html",
                  _contexto_legal())


@require_GET
@never_cache
def healthz(request):
    """Saude leve, sem dado sensivel: app, ambiente e banco.

    Em staging/producao, banco nao configurado e erro (503), nao
    sucesso: health check verde sem banco esconde deploy quebrado
    (M08). Em desenvolvimento/teste, segue informativo.
    """
    banco = "nao_configurado"
    status_http = 200
    ambiente = getattr(settings, "ERP_AMBIENTE", "desenvolvimento")
    alias_banco = "erp" if "erp" in settings.DATABASES else None
    if alias_banco:
        try:
            conexao = connections[alias_banco]
            with conexao.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            banco = "ok"
        except Exception:
            banco = "erro"
            status_http = 503
    elif ambiente in {"staging", "producao"}:
        status_http = 503
    return JsonResponse(
        {"status": "ok" if status_http == 200 else "erro",
         "app": "ok", "banco": banco, "ambiente": ambiente,
         "cache_compartilhado": bool(
             getattr(settings, "CACHE_COMPARTILHADO", False))},
        status=status_http)


def _403(request):
    return render(request, "403.html", status=403)


def _academia(request):
    academia = getattr(request, "academia_obj", None)
    if academia is not None:
        return academia
    academia_id = request.session.get("academia_id")
    if not academia_id:
        return None
    try:
        return Academia.objects.using(lgpd.alias()).filter(
            pk=academia_id).first()
    except DatabaseError:
        return None


def _ator(request):
    try:
        return get_user_model().objects.using(
            lgpd.alias()).filter(
                pk=request.session.get("user_id")).first()
    except DatabaseError:
        return None


def _autorizado(request, academia):
    """Revalida vinculo/conta: a rota e livre no bloqueio da
    academia suspensa, entao a prova mora aqui. Admin precisa
    de vinculo ativo; aluno/instrutor, do registro ligado a
    conta da sessao, na academia da sessao."""
    papel = request.session.get('papel')
    user_id = request.session.get('user_id')
    if academia is None or not user_id:
        return False
    try:
        if papel == 'admin':
            return VinculoAcademia.objects.using(
                lgpd.alias()).filter(
                    academia=academia, usuario_id=user_id,
                    papel='admin', ativo=True).exists()
        if papel == 'aluno':
            return AlunoEspelho.objects.using(
                lgpd.alias()).filter(
                    cod_aluno=request.session.get('cod_aluno'),
                    academia_id=academia.pk,
                    id_auth=user_id).exists()
        if papel == 'instrutor':
            return InstrutorEspelho.objects.using(
                lgpd.alias()).filter(
                    cod_instrutor=request.session.get(
                        'cod_instrutor'),
                    academia_id=academia.pk,
                    id_auth_id=user_id).exists()
    except DatabaseError:
        return False
    return False


def _titular(request):
    papel = request.session.get("papel")
    if papel not in ("aluno", "instrutor"):
        return None, None
    codigo = request.session.get(
        "cod_aluno" if papel == "aluno" else "cod_instrutor")
    return papel, codigo


def meus_dados(request):
    papel = request.session.get("papel")
    if papel not in ("aluno", "instrutor", "admin"):
        return _403(request)
    academia = _academia(request)
    if academia is not None and not _autorizado(request, academia):
        return _403(request)
    titular_papel, codigo = _titular(request)
    solicitacoes = []
    pendentes = []
    if academia is not None and lgpd.tabelas_disponiveis():
        try:
            if papel == "admin":
                pendentes = list(
                    SolicitacaoTitular.objects.using(
                        lgpd.alias()).filter(
                            academia=academia,
                            status=SolicitacaoTitular
                            .Status.PENDENTE)[:50])
            else:
                solicitacoes = list(
                    SolicitacaoTitular.objects.using(
                        lgpd.alias()).filter(
                            academia=academia,
                            papel=titular_papel,
                            cod_registro=codigo)[:10])
        except DatabaseError:
            solicitacoes, pendentes = [], []
    for pedido in solicitacoes + pendentes:
        pedido.prazo_resposta = lgpd.prazo_solicitacao(pedido)
        pedido.prazo_vencido = lgpd.solicitacao_vencida(pedido)
    if request.method == "POST":
        acao = request.POST.get("acao")
        # O navegador reduz a foto e reenvia o formulario;
        # esse reenvio ja perdeu o botao (acao=foto_enviar)
        # e a foto "nao salvava" sem erro nenhum. Arquivo de
        # foto presente sem acao e envio de foto.
        if not acao and request.FILES.get("foto"):
            acao = "foto_enviar"
        try:
            if academia is None:
                raise lgpd.ErroLgpd(
                    "Meus dados e da academia vinculada; sua "
                    "sessao atual nao tem academia.")
            if acao in ("foto_enviar", "foto_remover"):
                codigo_foto = (
                    codigo if papel in ("aluno", "instrutor")
                    else request.session.get("user_id"))
                tipo_foto = imagens.TIPO_POR_PAPEL[papel]
                try:
                    if acao == "foto_enviar":
                        processada = imagens.processar_foto(
                            request.FILES.get("foto"))
                        imagens.salvar(
                            academia.pk, tipo_foto, codigo_foto,
                            processada)
                        messages.success(
                            request, "Foto de perfil atualizada.")
                    elif imagens.remover(
                            academia.pk, tipo_foto, codigo_foto):
                        messages.success(
                            request, "Foto de perfil removida.")
                    else:
                        messages.info(
                            request,
                            "Voce nao tinha foto de perfil.")
                except imagens.ErroImagem as erro:
                    messages.error(request, str(erro))
            elif acao == "solicitar_exclusao" and \
                    papel in ("aluno", "instrutor"):
                solicitacao, criada = lgpd.solicitar_exclusao(
                    academia, titular_papel, codigo,
                    _ator(request),
                    request.POST.get("motivo", ""))
                if criada:
                    base._notificar(
                        request, [('admin', None)],
                        'lgpd_exclusao_solicitada',
                        'Solicitação de exclusão de dados',
                        f'Um {titular_papel} solicitou a exclusão '
                        'dos próprios dados. Decida em Privacidade '
                        '/ Meus dados dentro do prazo operacional; '
                        'nada foi apagado ainda.',
                        titular_papel, codigo)
                messages.success(request, (
                    "Solicitacao registrada. A administracao da "
                    "academia decide e voce acompanha o estado "
                    "aqui; nada foi apagado ainda."
                    if criada else
                    "Ja existe uma solicitacao pendente sua; "
                    "ela segue aguardando a administracao."))
            elif acao in ("aprovar", "recusar") and \
                    papel == "admin":
                solicitacao = lgpd.decidir_solicitacao(
                    academia,
                    request.POST.get("solicitacao_id"),
                    aprovar=acao == "aprovar",
                    ator=_ator(request),
                    motivo=request.POST.get("motivo", ""))
                base._notificar(
                    request,
                    [(solicitacao.papel,
                      solicitacao.cod_registro)],
                    'lgpd_exclusao_recusada'
                    if acao == "recusar" else
                    'lgpd_exclusao_concluida',
                    'Solicitação de exclusão recusada'
                    if acao == "recusar" else
                    'Solicitação de exclusão concluída',
                    'A administração recusou sua solicitação '
                    'de exclusão. Confira o motivo registrado '
                    'em Meus dados.'
                    if acao == "recusar" else
                    'Seus identificadores foram anonimizados. '
                    'Histórico financeiro e auditoria retidos '
                    'permanecem sem o seu nome.',
                    solicitacao.papel,
                    solicitacao.cod_registro)
                messages.success(request, (
                    "Solicitacao aprovada e dados anonimizados; "
                    "historico financeiro e auditoria retidos."
                    if acao == "aprovar" else
                    "Solicitacao recusada com motivo registrado."))
            else:
                return _403(request)
        except lgpd.ErroLgpd as erro:
            messages.error(request, str(erro))
        return redirect("meus_dados")
    return render(request, "lgpd/meus_dados.html", {
        "papel": papel,
        "academia": academia,
        "solicitacoes": solicitacoes,
        "pendentes": pendentes,
        "lgpd_disponivel": lgpd.tabelas_disponiveis(),
        "prazo_solicitacao_dias":
            lgpd.prazo_solicitacao_dias(),
        **_contexto_legal(),
    })


def _download(conteudo, nome, tipo):
    resposta = HttpResponse(conteudo, content_type=tipo)
    resposta["Content-Disposition"] = (
        f'attachment; filename="{nome}"')
    resposta["Cache-Control"] = "no-store"
    return resposta


@never_cache
def exportar_meus_dados(request, formato):
    if formato not in ("json", "csv"):
        return _403(request)
    papel, codigo = _titular(request)
    if papel is None or not codigo:
        return _403(request)
    academia = _academia(request)
    if academia is None or not _autorizado(request, academia):
        return _403(request)
    try:
        dados = lgpd.exportar_titular(papel, codigo, academia.pk)
    except lgpd.ErroLgpd as erro:
        messages.error(request, str(erro))
        return redirect("meus_dados")
    if formato == "csv":
        return _download(lgpd.para_csv(dados),
                         "meus-dados-erpway.csv",
                         "text/csv; charset=utf-8")
    return _download(lgpd.para_json(dados),
                     "meus-dados-erpway.json",
                     "application/json; charset=utf-8")


@never_cache
def exportar_academia(request, formato):
    if formato not in ("json", "csv"):
        return _403(request)
    if request.session.get("papel") != "admin":
        return _403(request)
    academia = _academia(request)
    if academia is None or not _autorizado(request, academia):
        return _403(request)
    dados = lgpd.exportar_academia(academia)
    if formato == "csv":
        return _download(lgpd.para_csv(dados),
                         "academia-erpway.csv",
                         "text/csv; charset=utf-8")
    return _download(lgpd.para_json(dados),
                     "academia-erpway.json",
                     "application/json; charset=utf-8")


def erro_403(request, exception=None):
    return render(request, "403.html", status=403)


def erro_404(request, exception=None):
    return render(request, "404.html", status=404)


def erro_500(request):
    return render(request, "500.html", status=500)
