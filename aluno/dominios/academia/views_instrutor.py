"""Academia, visao do instrutor: dashboard, fina (Fase 3).

Os dados vem de ``servicos_telas.dados_dashboard_instrutor``;
instrutor ve so os alunos dele.
"""

from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from ..core.base import pode_ver_instrutor
from . import servicos_telas
from .servicos_telas import obter_nome_instrutor  # noqa: F401


@never_cache
def dashboard_instrutor(request, cod_instrutor=None):
    if cod_instrutor is None:
        cod_instrutor = request.session.get('cod_instrutor')
        if cod_instrutor is None:
            return render(request, '403.html', status=403)
        return redirect('dashboard_instrutor', cod_instrutor=cod_instrutor)
    if not pode_ver_instrutor(request, cod_instrutor):
        return render(request, '403.html', status=403)
    contexto = servicos_telas.dados_dashboard_instrutor(
        cod_instrutor,
        nome_reserva=(request.session.get('nome_exibicao')
                      or request.session.get('username') or ''),
        academia_id=(getattr(
            getattr(request, 'academia_obj', None), 'pk', None)
            or request.session.get('academia_id')))
    return render(request, 'instrutor/dashboard.html', contexto)
