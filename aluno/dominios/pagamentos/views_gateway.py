"""Configuracao financeira da academia (gateway proprio).

So o admin da academia ve e salva; instrutor/aluno nao veem e o
dono da plataforma nao entra. Segredo nunca volta para a tela:
campo vazio mantem o atual.
"""

from django.contrib import messages
from django.db import DatabaseError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from ..core.base import so_admin
from ..core.servicos import ErroDominio
from . import gateway as gateway_mod


@require_http_methods(["GET", "POST"])
def financeiro_gateway(request):
    if not so_admin(request):
        return redirect("login")
    academia = getattr(request, "academia_obj", None)
    if academia is None or not academia.pk:
        messages.error(
            request,
            "Financeiro disponível só para academia vinculada.")
        return redirect("dashboard")
    if request.method == "POST" and \
            request.POST.get("acao") == "disparar_cobrancas":
        # So admin (trava acima): roda o ciclo automatico agora
        # -- Pix Automatico envia, cartao vencido cobra na hora.
        from . import servicos_metodos
        resultado = servicos_metodos. \
            disparar_cobrancas_automaticas(academia.pk)
        for erro in resultado["erros"]:
            messages.error(request, erro)
        for aviso in resultado.get("avisos", []):
            messages.info(request, aviso)
        if not resultado["erros"] or \
                resultado["pix_enviadas"] or \
                resultado.get("cartao_cobradas") or \
                resultado["assinaturas_atualizadas"]:
            messages.success(
                request,
                "Cobrança automática disparada: "
                f"{resultado['pix_enviadas']} cobrança(s) Pix "
                "Automático enviada(s), "
                f"{resultado.get('cartao_cobradas', 0)} "
                "cobrança(s) de cartão feita(s) agora"
                + (f", {resultado['cartao_recusadas']} "
                   "recusada(s)"
                   if resultado.get("cartao_recusadas") else "")
                + f" e {resultado['assinaturas_atualizadas']} "
                "assinatura(s) sincronizada(s) com o provedor. "
                "A baixa aparece aqui e no histórico do aluno.")
        return redirect("financeiro_gateway")
    if request.method == "POST" \
            and request.POST.get("acao") == "testar":
        try:
            mensagem = gateway_mod.testar_conexao(academia.pk)
        except ErroDominio as erro:
            messages.error(request, erro.mensagem)
        else:
            messages.success(request, mensagem)
        return redirect("financeiro_gateway")
    if request.method == "POST":
        dados = {
            "gateway": request.POST.get("gateway", "mercadopago"),
            "ambiente": request.POST.get("ambiente", "teste"),
            "public_key": request.POST.get("public_key", ""),
            "access_token": request.POST.get("access_token", ""),
            "webhook_secret": request.POST.get("webhook_secret", ""),
            "pix_automatico_psp_url": request.POST.get(
                "pix_automatico_psp_url", ""),
            "pix_automatico_chave": request.POST.get(
                "pix_automatico_chave", ""),
            "pix_automatico_token": request.POST.get(
                "pix_automatico_token", ""),
            "chave_pix": request.POST.get("chave_pix", ""),
            "nome_recebedor": request.POST.get("nome_recebedor", ""),
            "cidade_recebedor": request.POST.get(
                "cidade_recebedor", ""),
        }
        for nome, _r, _ok, _d in gateway_mod.METODOS:
            dados[nome] = request.POST.get(nome) == "on"
        ator = _ator(request)
        try:
            gateway_mod.salvar_configuracao(academia, dados, ator)
        except ErroDominio as erro:
            messages.error(request, erro.mensagem)
            return redirect("financeiro_gateway")
        except DatabaseError:
            messages.error(
                request,
                "A configuração financeira aguarda as migrations "
                "0019/0020 serem aplicadas. Nada foi salvo.")
            return redirect("financeiro_gateway")
        messages.success(
            request, "Configuração financeira salva.")
        return redirect("financeiro_gateway")
    from django.conf import settings

    from . import servicos_metodos
    base = (settings.ERP_BASE_URL or "").rstrip("/") or \
        request.build_absolute_uri("/").rstrip("/")
    return render(request, "financeiro_gateway.html", {
        "resumo": gateway_mod.resumo_para_admin(academia.pk, base),
        "academia_nome": academia.nome,
        "inadimplencia": servicos_metodos.inadimplencia(academia.pk),
        "assinaturas_automaticas":
            servicos_metodos.assinaturas_automaticas(academia.pk),
    })


def _academia_admin(request):
    if not so_admin(request):
        return None
    academia = getattr(request, "academia_obj", None)
    return academia if academia is not None and academia.pk else None


def _ator(request):
    # auth_user vive no PostgreSQL (alias erp), nao no SQLite
    # default: ler sem using() quebrava todo Salvar financeiro
    # com 500 (no such table: auth_user).
    from django.contrib.auth import get_user_model
    return get_user_model().objects.using(
        gateway_mod._alias()).filter(
        pk=request.session.get("user_id")).first()


@require_http_methods(["POST"])
def mercadopago_conectar(request):
    """Inicia a conexao autorizada: state anti-CSRF na sessao,
    ligado a academia e ao admin que clicou, com PKCE."""
    import secrets
    import time

    from django.conf import settings

    from ..core.servicos import ErroDominio
    from . import oauth_mp

    academia = _academia_admin(request)
    if academia is None:
        return redirect("login")
    state = secrets.token_urlsafe(32)
    verifier, challenge = ("", "")
    if settings.MERCADO_PAGO_OAUTH_PKCE:
        verifier, challenge = oauth_mp.gerar_pkce()
    request.session["mp_oauth"] = {
        "state": state,
        "verifier": verifier,
        "academia_id": academia.pk,
        "user_id": request.session.get("user_id"),
        "expira": int(time.time()) + 600,
    }
    try:
        return redirect(oauth_mp.url_autorizacao(state, challenge))
    except ErroDominio as erro:
        messages.error(request, str(erro))
        return redirect("financeiro_gateway")


@require_http_methods(["GET"])
def mercadopago_callback(request):
    """Volta do Mercado Pago: confere state/sessao/academia,
    troca o code por tokens da academia e guarda cifrado."""
    import hmac
    import time

    from ..core.servicos import ErroDominio
    from . import oauth_mp

    academia = _academia_admin(request)
    if academia is None:
        return redirect("login")
    esperado = request.session.pop("mp_oauth", None) or {}
    state = request.GET.get("state", "")
    valido = (
        esperado.get("state")
        and hmac.compare_digest(str(esperado["state"]), state)
        and esperado.get("academia_id") == academia.pk
        and esperado.get("user_id") == request.session.get("user_id")
        and int(esperado.get("expira") or 0) >= int(time.time()))
    if not valido:
        messages.error(
            request,
            "A conexão não foi concluída: a autorização não "
            "confere com esta sessão. Clique em Conectar "
            "Mercado Pago e tente de novo.")
        return redirect("financeiro_gateway")
    if request.GET.get("error") or not request.GET.get("code"):
        messages.error(
            request,
            "A autorização foi cancelada no Mercado Pago. "
            "Nada foi conectado.")
        return redirect("financeiro_gateway")
    try:
        dados = oauth_mp.trocar_codigo(
            request.GET["code"], esperado.get("verifier", ""))
        oauth_mp.salvar_conexao(academia, dados, ator=_ator(request))
    except ErroDominio as erro:
        messages.error(request, str(erro))
        return redirect("financeiro_gateway")
    except DatabaseError:
        messages.error(
            request,
            "A conexão aguarda a migration 0021 ser aplicada. "
            "Nada foi salvo.")
        return redirect("financeiro_gateway")
    messages.success(
        request,
        "Conta Mercado Pago da academia conectada. A mensalidade "
        "do aluno agora cai direto nela.")
    return redirect("financeiro_gateway")


@require_http_methods(["POST"])
def mercadopago_desconectar(request):
    academia = _academia_admin(request)
    if academia is None:
        return redirect("login")
    from . import oauth_mp
    try:
        oauth_mp.desconectar(academia, ator=_ator(request))
    except DatabaseError:
        messages.error(
            request,
            "Desconectar aguarda a migration 0021 ser aplicada.")
        return redirect("financeiro_gateway")
    messages.success(
        request,
        "Conta desconectada e tokens apagados do WayGym. Para "
        "revogar também no Mercado Pago, remova a autorização "
        "do WayGym na conta da academia.")
    return redirect("financeiro_gateway")


@require_http_methods(["POST"])
def stripe_conectar(request):
    """Stripe Connect OAuth: academia autoriza a plataforma."""
    import secrets
    import time
    from urllib.parse import urlencode

    from django.conf import settings

    academia = _academia_admin(request)
    if academia is None:
        return redirect("login")
    if not settings.STRIPE_CONNECT_CLIENT_ID:
        messages.error(
            request,
            "A conexão Stripe aguarda a plataforma WayGym ser "
            "configurada no servidor.")
        return redirect("financeiro_gateway")
    state = secrets.token_urlsafe(32)
    request.session["stripe_oauth"] = {
        "state": state, "academia_id": academia.pk,
        "user_id": request.session.get("user_id"),
        "expira": int(time.time()) + 600}
    base = (settings.ERP_BASE_URL or "").rstrip("/")
    parametros = {
        "response_type": "code",
        "client_id": settings.STRIPE_CONNECT_CLIENT_ID,
        "scope": "read_write", "state": state,
        "redirect_uri": f"{base}/financeiro/stripe/callback/"}
    return redirect(
        "https://connect.stripe.com/oauth/authorize?"
        + urlencode(parametros))


@require_http_methods(["GET"])
def stripe_callback(request):
    import hmac
    import time

    import requests
    from django.conf import settings

    academia = _academia_admin(request)
    if academia is None:
        return redirect("login")
    esperado = request.session.pop("stripe_oauth", None) or {}
    valido = (
        esperado.get("state")
        and hmac.compare_digest(str(esperado["state"]),
                                request.GET.get("state", ""))
        and esperado.get("academia_id") == academia.pk
        and esperado.get("user_id") == request.session.get("user_id")
        and int(esperado.get("expira") or 0) >= int(time.time()))
    if not valido or not request.GET.get("code"):
        messages.error(
            request,
            "A conexão Stripe não foi concluída ou foi cancelada.")
        return redirect("financeiro_gateway")
    try:
        resposta = requests.post(
            "https://connect.stripe.com/oauth/token",
            data={"grant_type": "authorization_code",
                  "code": request.GET["code"]},
            auth=(settings.STRIPE_PLATFORM_SECRET_KEY, ""),
            timeout=20)
        dados = resposta.json()
    except Exception:
        dados = {}
    if not dados.get("stripe_user_id"):
        messages.error(
            request,
            "A Stripe recusou a conexão. Confira a plataforma "
            "WayGym e tente de novo.")
        return redirect("financeiro_gateway")
    from ...models_plataforma import GatewayAcademia
    from ..plataforma.dois_fatores import cifrar_segredo
    config, _c = GatewayAcademia.objects.using(
        gateway_mod._alias()).get_or_create(academia=academia)
    config.gateway = "stripe"
    config.conta_externa_id = dados["stripe_user_id"]
    if dados.get("access_token"):
        config.access_token_cifrado = cifrar_segredo(
            dados["access_token"])
    config.origem_conexao = "oauth"
    config.oauth_status = "conectado"
    config.atualizado_por = _ator(request)
    config.save(using=gateway_mod._alias())
    messages.success(
        request, "Conta Stripe da academia conectada.")
    return redirect("financeiro_gateway")
