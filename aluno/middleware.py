"""Separacao de areas: academia x dono da plataforma.

- Anonimo: so login da academia (/), cadastro, webhook, estaticos e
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
"""

from types import SimpleNamespace

from django.http import HttpResponseNotFound
from django.shortcuts import redirect, render

from .autenticacao import PAPEL_DONO_PLATAFORMA

_PUBLICOS = ('/register/', '/webhook/', '/static/', '/favicon.ico',
             '/dono/login/')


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
        else:
            request.user = SimpleNamespace(is_authenticated=False)
            if caminho != '/' and not caminho.startswith(_PUBLICOS):
                if caminho.startswith('/dono/'):
                    return redirect('dono_login')
                return redirect('login')

        return self.get_response(request)
