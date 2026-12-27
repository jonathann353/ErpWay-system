"""Animacao pos-login por papel, com cards reais.

Depois do login com sucesso e antes da tela do papel:
admin ve variacao da versao 1 (particulas/aneis), instrutor
a versao 3 (grade KPI) e aluno a versao 2 (barra/placas).
Admin e instrutor veem os cards da versao 3 com dados do
banco no escopo do papel: alunos ativos, treinos vigentes
hoje e presenca das aulas experimentais resolvidas (a mesma
taxa do KPI da dashboard; sem aula resolvida, traco, nunca
percentual inventado). Falha de leitura nao trava a entrada:
card mostra traco e a animacao segue para o destino.
"""

import logging
from urllib.parse import urlparse

from django.shortcuts import redirect, render
from django.urls import reverse

from ..core import base, leituras_orm
from ..core.base import _hoje_sp, _parse_data, status_bool

logger = logging.getLogger(__name__)

VARIANTES = {
    'admin': 'particulas',
    'instrutor': 'grade',
    'aluno': 'barra',
    'dono_plataforma': 'particulas',
}


def _destino_papel(request):
    papel = request.session.get('papel')
    if papel == 'admin':
        return reverse('dashboard')
    if papel == 'instrutor' and request.session.get('cod_instrutor'):
        return reverse('dashboard_instrutor',
                       args=[request.session['cod_instrutor']])
    if papel == 'aluno' and request.session.get('cod_aluno'):
        return reverse('perfil', args=[request.session['cod_aluno']])
    if papel == 'dono_plataforma':
        return reverse('dono_dashboard')
    return None


def _destino_guardado(request):
    bruto = request.session.pop('animacao_destino', '')
    analisado = urlparse(bruto or '')
    if (analisado.scheme or analisado.netloc
            or not analisado.path.startswith('/')
            or analisado.path.startswith('//')
            or '\\' in analisado.path
            or analisado.path.startswith(
                ('/bem-vindo/', '/confirmar-dispositivo/'))):
        return _destino_papel(request)
    papel = request.session.get('papel')
    if papel == 'dono_plataforma' and not analisado.path.startswith('/dono/'):
        return _destino_papel(request)
    if papel != 'dono_plataforma' and analisado.path.startswith('/dono/'):
        return _destino_papel(request)
    return bruto


def _treino_vigente_hoje(treino, hoje):
    if status_bool(treino.get('conclusao')) is True:
        return False
    inicio = _parse_data(treino.get('data_inicio'))
    fim = _parse_data(treino.get('data_final'))
    if inicio is not None and inicio > hoje:
        return False
    if fim is not None and fim < hoje:
        return False
    return inicio is not None or fim is not None


def cards_reais(papel, cod_instrutor=None, hoje=None):
    """Cards do banco no escopo do papel; None vira traco."""
    from ..academia.servicos import resumo_aulas_experimentais

    hoje = hoje or _hoje_sp()
    cards = {'alunos_ativos': None, 'treinos_hoje': None,
             'presenca': None}
    try:
        if papel == 'instrutor':
            alunos = leituras_orm.alunos_do_instrutor(
                cod_instrutor,
                lambda: base._fallback_linhas(
                    'aluno', {'Cod_instrutor': cod_instrutor}))
            treinos = leituras_orm.treinos_validade(
                lambda: base._fallback_linhas(
                    'treino', {'cod_instrutor': cod_instrutor}),
                cod_instrutor=cod_instrutor)
            aulas = leituras_orm.aulas_experimentais(
                lambda: base._fallback_linhas(
                    'aulas_experimentais',
                    {'cod_instrutor': cod_instrutor}),
                cod_instrutor=cod_instrutor, limite=1000)
        else:
            alunos = leituras_orm.alunos(
                lambda: base._fallback_linhas('aluno'))
            treinos = leituras_orm.treinos_validade(
                lambda: base._fallback_linhas('treino'))
            aulas = leituras_orm.aulas_experimentais(
                lambda: base._fallback_linhas('aulas_experimentais'),
                limite=1000)
    except Exception:
        logger.exception('Falha ao ler cards da animacao pos-login')
        return cards
    cards['alunos_ativos'] = sum(
        1 for aluno in alunos or []
        if status_bool(aluno.get('status')) is True)
    cards['treinos_hoje'] = sum(
        1 for treino in treinos or []
        if _treino_vigente_hoje(treino, hoje))
    cards['presenca'] = resumo_aulas_experimentais(
        aulas)['taxa_presenca']
    return cards


def bem_vindo(request):
    papel = request.session.get('papel')
    if papel not in VARIANTES or not request.session.get('user_id'):
        return redirect('login')
    destino = _destino_guardado(request)
    if not destino:
        return redirect('login')
    contexto = {
        'variante': VARIANTES[papel],
        'papel': papel,
        'destino': destino,
        'nome_exibicao': request.session.get('nome_exibicao') or '',
        'cards': (cards_reais(
            papel, request.session.get('cod_instrutor'))
            if papel in ('admin', 'instrutor') else None),
        # Grade 7x5 formando W (versao 3 do instrutor).
        'grade': [
            (linha, coluna, coluna in (0, 6) or
             (linha >= 2 and coluna in (1, 5)) or
             (linha == 4 and coluna == 3) or
             (linha == 3 and coluna in (2, 4)))
            for linha in range(5) for coluna in range(7)
        ],
    }
    resposta = render(request, 'animacao_pos_login.html', contexto)
    resposta['Cache-Control'] = 'no-store'
    return resposta
