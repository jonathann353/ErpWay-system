"""Separacao de areas: academia x dono da plataforma.

- Anonimo: so login da academia (/), pagina de acesso por
  convite (/register/, sem criar conta), webhook, estaticos e
  o login proprio do dono (/dono/login/). Qualquer outra rota do
  dono cai no login do dono; o resto, no login da academia.
- Sessao de academia (admin/instrutor/aluno): nunca abre /dono/* --
  a view do dono responde 403. Admin da academia, mesmo
  superusuario, nao e dono da plataforma.
- Sessao do dono (papel dono_plataforma): so abre /dono/* e
  estaticos. Dashboard, perfil, pagamentos e area do instrutor
  respondem 403; para trocar de area, sair ou entrar pelo outro
  login (o POST de login faz flush da sessao anterior).
- /plataforma/ nao existe mais: 404 para todo mundo, sem porta
  paralela para a area do dono.
- Admin vinculado a uma academia (aceite de convite) so opera com
  a academia em trial/ativa: suspensa/cancelada bloqueia a area
  da academia com mensagem clara, sem apagar nada. Conta legada
  sem ``academia_id`` na sessao nao muda nesta etapa.
"""

from types import SimpleNamespace

from django.http import HttpResponseNotFound
from django.shortcuts import redirect, render

from .autenticacao import PAPEL_DONO_PLATAFORMA

_PUBLICOS = ('/register/', '/webhook/', '/static/', '/favicon.ico',
             '/dono/login/', '/convite/')

# Rotas que o admin vinculado ainda alcanca com a academia
# suspensa/cancelada: sair, login e o proprio aceite de convite.
_LIVRES_BLOQUEIO = ('/logout/', '/static/', '/favicon.ico',
                    '/convite/', '/dono/login/')


class SimpleUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        caminho = request.path

        if caminho.startswith('/plataforma/') or caminho == '/plataforma':
            return HttpResponseNotFound('Pagina nao encontrada.')

        user_id = request.session.get('user_id')
        username = request.session.get('username')
        papel = request.session.get('papel')

        if user_id and username:
            request.user = SimpleNamespace(
                id=user_id, username=username, is_authenticated=True)
            if papel == PAPEL_DONO_PLATAFORMA:
                # Dono so navega na propria area. Os logins ficam
                # acessiveis para trocar de conta com flush no POST.
                if not (caminho.startswith('/dono/')
                        or caminho.startswith(('/static/', '/favicon.ico'))
                        or caminho == '/'):
                    return render(request, '403.html', status=403)
            elif request.session.get('academia_id') \
                    and caminho != '/' \
                    and not caminho.startswith(_LIVRES_BLOQUEIO) \
                    and not caminho.startswith('/dono/'):
                bloqueio = _bloqueio_academia(request)
                if bloqueio is not None:
                    return bloqueio
        else:
            request.user = SimpleNamespace(is_authenticated=False)
            if caminho != '/' and not caminho.startswith(_PUBLICOS):
                if caminho.startswith('/dono/'):
                    return redirect('dono_login')
                return redirect('login')

        return self.get_response(request)


def _bloqueio_academia(request):
    """403 com mensagem se a academia do vinculo nao esta operante.

    Consulta a cada pedido do admin vinculado: suspender/cancelar
    na area do dono vale na hora, sem esperar novo login. Falha de
    leitura fecha a porta (nao opera no escuro) com mensagem
    generica; sair continua possivel.
    """
    from django.db import DatabaseError

    from .models_plataforma import Academia

    academia_id = request.session.get('academia_id')
    try:
        academia = Academia.objects.filter(pk=academia_id).first()
    except DatabaseError:
        academia = None
    if academia is not None and academia.operante:
        return None
    nome = (academia.nome if academia else
            request.session.get('academia_nome') or 'Sua academia')
    if academia is not None and academia.status == Academia.Status.SUSPENSA:
        mensagem = (
            f"A academia {nome} está suspensa no momento. "
            "A operação está pausada e nada foi apagado. "
            "Fale com o dono da plataforma para reativar.")
    elif academia is not None \
            and academia.status == Academia.Status.CANCELADA:
        mensagem = (
            f"O cadastro da academia {nome} foi cancelado. "
            "Os dados ficam guardados e auditados. "
            "Fale com o dono da plataforma.")
    else:
        mensagem = (
            "Não foi possível confirmar o status da sua academia "
            "agora. Tente de novo em alguns minutos.")
    return render(request, 'plataforma/academia_bloqueada.html',
                  {'academia_nome': nome, 'mensagem': mensagem},
                  status=403)
