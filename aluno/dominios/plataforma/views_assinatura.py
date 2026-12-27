"""Assinatura do sistema na tela do admin da academia.

O admin ve a assinatura da propria academia e paga a cobranca
pendente por Pix. Instrutor/aluno nao veem; dono nao entra
(papel separado). Pagar segue livre mesmo em somente leitura:
e o caminho para voltar a operar.
"""

from django.http import JsonResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from ..core.base import so_admin
from ..core.servicos import ErroDominio
from . import cobranca_saas


@require_POST
def assinatura_pix(request, cobranca_id):
    if not so_admin(request):
        return JsonResponse({"error": "Não autorizado."}, status=403)
    academia = getattr(request, "academia_obj", None)
    if academia is None or not academia.pk:
        return JsonResponse(
            {"error": "Assinatura disponível só para academia "
                      "vinculada. Fale com o dono da plataforma."},
            status=403)
    from django.contrib.auth import get_user_model
    from ..contas import convites
    ator = get_user_model().objects.using(convites.alias()).filter(
        pk=request.session.get("user_id")).first()
    try:
        resultado = cobranca_saas.gerar_pix(
            academia, cobranca_id, request.POST, ator)
    except ErroDominio as erro:
        return JsonResponse(
            {"error": erro.mensagem}, status=erro.status)
    return JsonResponse(resultado.dados)
