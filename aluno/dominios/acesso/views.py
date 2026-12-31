"""Tela Acesso do admin e API do conector de catraca.

Web: so o admin da academia (padrao do Financeiro: modo manda
nos campos, salvar antes de testar, segredo nao volta para a
tela). API: o conector na recepcao autentica pela chave da
academia e pergunta a decisao, sincroniza a lista de
autorizados e devolve passagens do sistema atual.
"""

import json

from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from ..core.base import so_admin
from ..core.servicos import ErroDominio
from . import servicos


def _ator(request):
    from django.contrib.auth import get_user_model
    return get_user_model().objects.using(
        servicos._alias()).filter(
        pk=request.session.get("user_id")).first()


@require_http_methods(["GET", "POST"])
def acesso_admin(request):
    if not so_admin(request):
        return redirect("login")
    academia = getattr(request, "academia_obj", None)
    if academia is None or not academia.pk:
        messages.error(
            request,
            "Acesso disponível só para academia vinculada.")
        return redirect("dashboard")
    chave_nova = ""
    simulacao = None
    if request.method == "POST":
        acao = request.POST.get("acao", "salvar")
        if acao == "simular":
            config = servicos.configuracao(academia.pk)
            if config is None:
                messages.error(
                    request,
                    "Salve o acesso primeiro para simular uma "
                    "passagem com as regras da academia.")
            else:
                simulacao = servicos.decidir(
                    config,
                    request.POST.get("identificador", ""),
                    direcao=request.POST.get("direcao", "entrada"),
                    metodo="simulador", origem="simulador")
        elif acao == "testar":
            config = servicos.configuracao(academia.pk)
            if config is None or not config.conector_configurado:
                messages.error(
                    request,
                    "Salve primeiro: o teste prova a configuração "
                    "salva e a chave do conector.")
            elif config.conector_visto_em:
                messages.success(
                    request,
                    "Conector já falou com o WayGym em "
                    + config.conector_visto_em.strftime(
                        "%d/%m/%Y às %H:%M")
                    + ". A decisão de passagem está respondendo.")
            else:
                messages.info(
                    request,
                    "Configuração salva e chave gerada. O conector "
                    "ainda não chamou o WayGym: instale-o na "
                    "recepção com a chave e o endereço abaixo.")
        else:
            dados = {
                "ativo": request.POST.get("ativo") == "on",
                "modo": request.POST.get("modo", "rede"),
                "catraca_host": request.POST.get("catraca_host", ""),
                "catraca_porta": request.POST.get(
                    "catraca_porta", ""),
                "rele_pulso_ms": request.POST.get(
                    "rele_pulso_ms", "500"),
                "rele_canal": request.POST.get("rele_canal", "1"),
                "sincronizacao_url": request.POST.get(
                    "sincronizacao_url", ""),
                "bloquear_inadimplente": request.POST.get(
                    "bloquear_inadimplente") == "on",
                "carencia_dias": request.POST.get(
                    "carencia_dias", "5"),
                "permitir_experimental": request.POST.get(
                    "permitir_experimental") == "on",
                "anti_passback": request.POST.get(
                    "anti_passback") == "on",
                "offline": request.POST.get(
                    "offline", "ultima_lista"),
                "gerar_chave": request.POST.get(
                    "gerar_chave") == "on",
            }
            try:
                chave_nova = servicos.salvar_configuracao(
                    academia, dados, _ator(request))
            except ErroDominio as erro:
                messages.error(request, erro.mensagem)
                return redirect("acesso_admin")
            messages.success(
                request, "Configuração de acesso salva.")
            if not chave_nova:
                return redirect("acesso_admin")
    base = (settings.ERP_BASE_URL or "").rstrip("/") or \
        request.build_absolute_uri("/").rstrip("/")
    return render(request, "acesso_catraca.html", {
        "resumo": servicos.resumo_para_admin(academia.pk, base),
        "academia_nome": academia.nome,
        "chave_nova": chave_nova,
        "simulacao": simulacao,
    })


def _config_da_chave(request):
    cabecalho = request.headers.get("Authorization", "")
    chave = ""
    if cabecalho.lower().startswith("bearer "):
        chave = cabecalho[7:].strip()
    return servicos.academia_da_chave(chave)


def _corpo(request):
    try:
        dados = json.loads(request.body or b"{}")
    except (ValueError, TypeError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _recusa(mensagem, status=401):
    return JsonResponse(
        {"liberado": False, "motivo": mensagem}, status=status)


@csrf_exempt
@require_http_methods(["POST"])
def api_decidir(request):
    """Conector pergunta: esta credencial pode passar agora?"""
    config = _config_da_chave(request)
    if config is None:
        return _recusa(
            "Chave do conector não reconhecida. Confira a chave "
            "gerada na tela Acesso da academia.")
    dados = _corpo(request)
    resultado = servicos.decidir(
        config, dados.get("identificador", ""),
        direcao=dados.get("direcao", "entrada"),
        metodo=dados.get("metodo", ""), origem="conector")
    resultado["rele_pulso_ms"] = config.rele_pulso_ms
    resultado["rele_canal"] = config.rele_canal
    return JsonResponse(resultado)


@csrf_exempt
@require_http_methods(["GET"])
def api_sincronizar(request):
    """Lista de autorizados p/ offline e p/ o sistema atual."""
    config = _config_da_chave(request)
    if config is None:
        return _recusa("Chave do conector não reconhecida.")
    if not config.ativo:
        return JsonResponse(
            {"liberado": False,
             "motivo": "Controle de acesso desligado nesta "
                       "academia.", "pessoas": []})
    return JsonResponse(servicos.lista_autorizados(config))


@csrf_exempt
@require_http_methods(["POST"])
def api_eventos(request):
    """Passagem registrada no sistema atual volta para ca.

    Registra sem redecidir: quem liberou foi o sistema da
    academia com a lista sincronizada; aqui fica o historico e
    a base do anti-passback.
    """
    config = _config_da_chave(request)
    if config is None:
        return _recusa("Chave do conector não reconhecida.")
    dados = _corpo(request)
    pessoa = servicos._identificar(
        config.academia_id, dados.get("identificador", ""))
    papel, codigo, nome = (
        (pessoa[0], pessoa[1], pessoa[2]) if pessoa
        else ("", None, ""))
    _, RegistroAcesso = servicos._modelos()
    RegistroAcesso.objects.using(servicos._alias()).create(
        academia_id=config.academia_id, papel=papel, codigo=codigo,
        nome=nome,
        identificador=str(dados.get("identificador", ""))[:80],
        metodo=str(dados.get("metodo", ""))[:30],
        direcao=(dados.get("direcao")
                 if dados.get("direcao") in {"entrada", "saida"}
                 else "entrada"),
        liberado=bool(dados.get("liberado")),
        motivo=str(dados.get("motivo", ""))[:200],
        origem="sistema_atual")
    return JsonResponse({"registrado": True})
