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
        }
        for nome, _r, _ok, _d in gateway_mod.METODOS:
            dados[nome] = request.POST.get(nome) == "on"
        from django.contrib.auth import get_user_model
        ator = get_user_model().objects.filter(
            pk=request.session.get("user_id")).first()
        try:
            gateway_mod.salvar_configuracao(academia, dados, ator)
        except DatabaseError:
            messages.error(
                request,
                "A configuração financeira aguarda as migrations "
                "0019/0020 serem aplicadas. Nada foi salvo.")
            return redirect("financeiro_gateway")
        messages.success(
            request, "Configuração financeira salva.")
        return redirect("financeiro_gateway")
    from . import servicos_metodos
    return render(request, "financeiro_gateway.html", {
        "resumo": gateway_mod.resumo_para_admin(academia.pk),
        "academia_nome": academia.nome,
        "inadimplencia": servicos_metodos.inadimplencia(academia.pk),
    })
