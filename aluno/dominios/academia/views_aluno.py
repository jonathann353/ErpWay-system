"""Academia, visao do aluno: o proprio perfil, fina (Fase 3).

Aluno ve so o que e dele: treino, avaliacao e faturamento.
Os dados vem de ``servicos_telas.dados_perfil``.
"""

from django.contrib import messages
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from ..core.base import pode_ver_aluno
from . import servicos_telas


@never_cache
def perfil(request, cod_aluno):
    if not pode_ver_aluno(request, cod_aluno):
        return render(request, '403.html', status=403)
    erros, contexto = servicos_telas.dados_perfil(cod_aluno)
    # S08: instrutor nao ve documento nem financeiro do aluno.
    contexto["mostrar_financeiro"] = (
        request.session.get("papel") == "aluno")
    if not contexto["mostrar_financeiro"]:
        for chave in ("pagamentos", "pix_pendente", "status",
                      "valor", "valor_mensalidade",
                      "valor_mensalidade_fmt", "plano_nome"):
            contexto.pop(chave, None)
        contexto["pagamentos"] = []
        aluno = contexto.get("aluno") or {}
        for chave in ("documento", "cpf", "identificationType"):
            aluno.pop(chave, None)
    for erro in erros:
        messages.error(request, erro)
    return render(request, 'aluno/perfil.html', contexto)
