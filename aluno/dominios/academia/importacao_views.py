"""Telas de importacao e onboarding.

Admin importa so para a academia dele e valida a fila da
propria academia; instrutor da OK/sinaliza so aluno dele;
aluno/instrutor completam so o proprio cadastro. Dono da
plataforma nao entra aqui (middleware + papel): sem
impersonacao. Trial vencido somente leitura bloqueia as
escritas no middleware, como o resto da operacao.
"""

import secrets

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import DatabaseError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from ..academia import importacao

from ..academia import onboarding
from ...models_plataforma import Academia, LoteImportacao


def _academia(request):
    academia = getattr(request, "academia_obj", None)
    if academia is not None:
        return academia
    academia_id = request.session.get("academia_id")
    if not academia_id:
        return None
    try:
        return Academia.objects.using(importacao.alias()).filter(
            pk=academia_id).first()
    except DatabaseError:
        return None


def _ator(request):
    try:
        return get_user_model().objects.using(
            importacao.alias()).filter(
                pk=request.session.get("user_id")).first()
    except DatabaseError:
        return None


def _403(request):
    return render(request, "403.html", status=403)


def importacao_view(request):
    if request.session.get("papel") != "admin":
        return _403(request)
    academia = _academia(request)
    contexto = {
        "academia": academia,
        "disponivel": importacao.tabelas_disponiveis(),
        "previa": None,
        "token_previa": "",
        "lotes": [],
        "fila": [],
    }
    if academia is None:
        contexto["aviso"] = (
            "Importacao e da academia vinculada: sessao legada "
            "sem academia nao importa. Entre pelo convite da "
            "academia para implantar os dados dela.")
        return render(request, "plataforma/importacao.html",
                      contexto)
    if not contexto["disponivel"]:
        contexto["aviso"] = (
            "Importacao aguardando a migration 0008 ser aplicada "
            "no passo de migrations (backup, plano e "
            "autorizacao). Nada e gravado ate la.")
        return render(request, "plataforma/importacao.html",
                      contexto)

    if request.method == "POST":
        acao = request.POST.get("acao")
        try:
            if acao == "previa":
                arquivo = request.FILES.get("planilha")
                if arquivo is None:
                    raise importacao.ErroImportacao(
                        "Escolha a planilha para a previa.")
                linhas, arquivo_hash = importacao.ler_arquivo(
                    arquivo)
                previa = importacao.validar(academia, linhas)
                token = secrets.token_urlsafe(24)
                cache.set(f"importacao_previa:{token}", {
                    "academia_id": academia.pk,
                    "ator_id": request.session.get("user_id"),
                    "arquivo_hash": arquivo_hash,
                    "nome_arquivo": arquivo.name,
                    "linhas": linhas,
                }, timeout=900)
                contexto["previa"] = previa
                contexto["token_previa"] = token
            elif acao == "confirmar":
                token = request.POST.get("token_previa", "")
                guardado = cache.get(f"importacao_previa:{token}")
                if not guardado or guardado["academia_id"] != \
                        academia.pk or guardado["ator_id"] != \
                        request.session.get("user_id"):
                    raise importacao.ErroImportacao(
                        "Previa expirada. Envie a planilha de novo "
                        "para conferir antes de gravar.")
                lote = importacao.importar(
                    academia, guardado["linhas"],
                    guardado["arquivo_hash"],
                    guardado["nome_arquivo"], _ator(request),
                    request.session.get("username", ""))
                cache.delete(f"importacao_previa:{token}")
                conferencia = lote.conferencia
                messages.success(
                    request,
                    f"Importacao concluida (lote {lote.pk}): "
                    f"{conferencia['alunos_ativos']} alunos "
                    f"ativos, mensalidades somando R$ "
                    f"{conferencia['soma_mensalidades']}, "
                    f"{conferencia['vencimentos_7_dias']} "
                    "vencimento(s) em 7 dias, dividas abertas "
                    f"R$ {conferencia['dividas_abertas']}. "
                    "Acesso dos importados nasce por convite, "
                    "sem senha migrada.")
                return redirect("importacao")
            elif acao == "desfazer":
                lote = LoteImportacao.objects.using(
                    importacao.alias()).filter(
                        pk=request.POST.get("lote_id"),
                        academia=academia).first()
                if lote is None:
                    raise importacao.ErroImportacao(
                        "Lote fora da sua academia.")
                importacao.desfazer_lote(
                    academia, lote, _ator(request),
                    request.session.get("username", ""))
                messages.success(
                    request, f"Lote {lote.pk} desfeito.")
                return redirect("importacao")
            elif acao == "validar":
                onboarding.validar_admin(
                    academia, request.POST.get("conferencia_id"),
                    _ator(request))
                messages.success(request, "Cadastro validado.")
                return redirect("importacao")
            elif acao == "validar_lote":
                validados, recusados = \
                    onboarding.validar_lote_admin(
                        academia, _ator(request))
                messages.success(
                    request,
                    f"{validados} cadastro(s) validado(s) em lote.")
                for recusa in recusados:
                    messages.warning(request, recusa)
                return redirect("importacao")
            elif acao in ("resolver", "devolver"):
                onboarding.resolver_ou_devolver(
                    academia, request.POST.get("conferencia_id"),
                    acao, _ator(request))
                messages.success(
                    request, "Divergencia tratada na fila.")
                return redirect("importacao")
        except (importacao.ErroImportacao,
                onboarding.ErroOnboarding) as erro:
            messages.error(request, str(erro))
        except DatabaseError:
            messages.error(
                request,
                "Nao foi possivel concluir agora. Nada foi "
                "gravado pela metade: a importacao e "
                "transacional.")

    contexto["lotes"] = list(
        LoteImportacao.objects.using(importacao.alias()).filter(
            academia=academia)[:10])
    contexto["fila"] = onboarding.fila(academia)
    return render(request, "plataforma/importacao.html", contexto)


def modelo_planilha(request):
    if request.session.get("papel") != "admin":
        return _403(request)
    resposta = HttpResponse(
        importacao.modelo_csv(),
        content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = (
        'attachment; filename="modelo-importacao-erpway.csv"')
    return resposta


def conferencia_instrutor(request):
    if request.session.get("papel") != "instrutor":
        return _403(request)
    academia = _academia(request)
    cod_instrutor = request.session.get("cod_instrutor")
    contexto = {"academia": academia, "fila": [],
                "disponivel": onboarding.disponivel()}
    if academia is None or not cod_instrutor:
        contexto["aviso"] = (
            "Fila de conferencia e da academia vinculada.")
        return render(request, "plataforma/conferencia.html",
                      contexto)
    if request.method == "POST":
        try:
            cod_aluno = int(request.POST.get("cod_aluno") or 0)
            if request.POST.get("acao") == "ok":
                onboarding.ok_instrutor(
                    academia, cod_aluno, cod_instrutor,
                    _ator(request))
                messages.success(
                    request, "OK registrado; o admin valida e "
                    "fecha o cadastro.")
            elif request.POST.get("acao") == "sinalizar":
                onboarding.sinalizar(
                    academia, cod_aluno, cod_instrutor,
                    request.POST.get("divergencia", ""),
                    _ator(request))
                messages.success(
                    request, "Divergencia sinalizada para o "
                    "admin e o aluno corrigirem.")
            return redirect("conferencia_instrutor")
        except (ValueError, onboarding.ErroOnboarding) as erro:
            messages.error(request, str(erro))
    contexto["fila"] = onboarding.fila(
        academia, cod_instrutor=cod_instrutor)
    return render(request, "plataforma/conferencia.html", contexto)


def completar_cadastro(request):
    papel = request.session.get("papel")
    if papel not in ("aluno", "instrutor"):
        return _403(request)
    academia = _academia(request)
    codigo = request.session.get(
        "cod_aluno" if papel == "aluno" else "cod_instrutor")
    destino = ("perfil" if papel == "aluno"
               else "dashboard_instrutor")
    destino_kwargs = (
        {"cod_aluno": codigo} if papel == "aluno"
        else {"cod_instrutor": codigo})
    if academia is None or not codigo:
        messages.warning(
            request,
            "Completar cadastro e da academia vinculada; sua "
            "sessao atual segue normal.")
        return redirect(destino, **destino_kwargs)
    conferencia = onboarding.obter_ou_criar(
        academia, papel, codigo)
    if conferencia is None:
        messages.warning(
            request,
            "Conferencia aguardando a migration 0008; seu uso "
            "segue normal.")
        return redirect(destino, **destino_kwargs)
    if request.method == "POST":
        try:
            if request.POST.get("acao") == "pular":
                onboarding.adiar_lembrete(
                    academia, papel, codigo, _ator(request))
                messages.info(
                    request,
                    "Tudo bem: voce usa o sistema normal e "
                    "completa depois pelo lembrete.")
                return redirect(destino, **destino_kwargs)
            conferencia = onboarding.completar(
                academia, papel, codigo, request.POST,
                _ator(request))
            if conferencia.estado == "completado":
                messages.success(
                    request,
                    "Cadastro completado. O instrutor confere e "
                    "o admin valida; dado sensivel novo so vale "
                    "depois da validacao.")
            else:
                messages.info(
                    request,
                    "Dados salvos. Ainda faltam: "
                    + ", ".join(conferencia.campos_pendentes)
                    + ". Voce pode completar depois.")
            return redirect(destino, **destino_kwargs)
        except onboarding.ErroOnboarding as erro:
            messages.error(request, str(erro))
    reg = onboarding.registro(papel, codigo)
    return render(request, "plataforma/completar_cadastro.html", {
        "papel": papel,
        "registro": reg,
        "conferencia": conferencia,
        "faltantes": onboarding.campos_faltantes(papel, reg),
        "voltar_url": reverse(destino, kwargs=destino_kwargs),
    })
