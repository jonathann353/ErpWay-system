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
  da academia com mensagem clara, sem apagar nada.
- B01/B03: a requisicao de academia roda no escopo de tenant da
  sessao (``aluno/tenant.py``) e revalida a cada pedido vinculo
  ativo, academia operante e conta ativa. Revogar o admin ou
  desativar a conta derruba a sessao na hora. Sessao legada sem
  academia_id fica no escopo legado (so dados com academia_id
  nulo), nunca nos dados de uma academia vinculada.
"""

import logging
import random
import time
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import urlparse

from django.contrib import messages
from django.http import HttpResponseNotFound, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from ..core import dispositivos, tenant
from ..contas.autenticacao import PAPEL_DONO_PLATAFORMA

_PUBLICOS = ('/register/', '/webhook/', '/static/', '/favicon.ico',
             '/dono/login/', '/convite/', '/privacidade/',
             '/termos/', '/healthz/')

# Rotas que o admin vinculado ainda alcanca com a academia
# suspensa/cancelada: sair, login e o proprio aceite de convite.
_LIVRES_BLOQUEIO = ('/logout/', '/confirmar-dispositivo/',
                    '/static/', '/favicon.ico',
                    '/convite/', '/dono/login/',
                    '/privacidade/', '/termos/', '/healthz/',
                    '/meus-dados/')

# B04: no trial vencido (somente leitura) estas escritas seguem
# livres -- sair, marcar notificacao como lida e o webhook que
# reconcilia pagamento ja gerado (sem sessao de academia).
_LIVRES_SOMENTE_LEITURA = ('/logout/', '/notificacoes/lidas/',
                           '/assinatura/',
                           '/webhook/', '/convite/', '/dono/',
                           '/meus-dados/')
_METODOS_ESCRITA = ('POST', 'PUT', 'PATCH', 'DELETE')
_LIVRES_DISPOSITIVO = (
    '/confirmar-dispositivo/', '/logout/', '/dono/sair/',
    '/dono/login/', '/static/', '/favicon.ico', '/privacidade/',
    '/termos/', '/healthz/', '/webhook/', '/convite/')
_SENSIVEIS_POST = (
    '/Aluno/excluir/', '/instrutor/excluir/',
    '/convite-primeiro-acesso/', '/importacao/',
    '/dono/academias/')
_SENSIVEIS_QUALQUER = (
    '/meus-dados/exportar.', '/meus-dados/academia.')

logger = logging.getLogger(__name__)
_CACHE_REVALIDACAO_SEGUNDOS = 20
_TOLERANCIA_TRANSITORIA_SEGUNDOS = 300
_MODULOS_SNAPSHOT = (
    'pix_manual', 'aulas_experimentais', 'notificacoes',
    'relatorios_pdf')
MENSAGEM_SOMENTE_LEITURA = (
    'A academia está somente leitura (trial encerrado ou '
    'mensalidade do sistema vencida). Você pode consultar os '
    'dados, mas não cadastrar, editar, cobrar ou operar até a '
    'assinatura ser regularizada.')


# Pacote 8 (M07) + Tailwind compilado: CSP sem 'unsafe-eval'.
# O CSS do Tailwind e compilado no build (static/css/tailwind.css,
# regenerar com npm run css); o Alpine saiu das abas do admin
# (avaliava expressao com Function). Blocos <script>/<style>
# inline levam nonce por requisicao; 'unsafe-inline' resta so
# nos atributos (onclick/style= das telas atuais), via
# script-src-attr/style-src-attr, sem liberar bloco injetado.
CSP_MODELO = (
    "default-src 'self'; "
    "script-src 'self' 'nonce-{nonce}' "
    "https://cdn.jsdelivr.net https://cdnjs.cloudflare.com "
    "https://sdk.mercadopago.com; "
    "script-src-attr 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com "
    "https://cdnjs.cloudflare.com; "
    "style-src-elem 'self' 'nonce-{nonce}' "
    "https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
    "style-src-attr 'unsafe-inline'; "
    "font-src 'self' data: https://fonts.gstatic.com "
    "https://cdnjs.cloudflare.com; "
    "img-src 'self' data: blob: https://raw.githubusercontent.com "
    "https:; "
    "connect-src 'self' https://api.mercadopago.com; "
    "media-src 'self' data: blob:; "
    "worker-src 'self' blob:; object-src 'none'; "
    "frame-src https://*.mercadopago.com "
    "https://*.mercadolibre.com; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
# Compatibilidade com testes/imports antigos: modelo sem nonce
# aplicado (nunca vai para a resposta assim).
CSP_PADRAO = CSP_MODELO


def _csp_com_nonce(nonce):
    return CSP_MODELO.format(nonce=nonce)


class CabecalhosSegurancaMiddleware:
    """CSP/CORP em toda resposta, inclusive erro e redirect."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        import secrets
        request.csp_nonce = secrets.token_urlsafe(16)
        resposta = self.get_response(request)
        from django.conf import settings
        resposta.headers.setdefault(
            'Content-Security-Policy',
            getattr(settings, 'ERP_CONTENT_SECURITY_POLICY', '')
            or _csp_com_nonce(request.csp_nonce))
        resposta.headers.setdefault(
            'Cross-Origin-Resource-Policy', 'same-origin')
        resposta.headers.setdefault(
            'X-Permitted-Cross-Domain-Policies', 'none')
        return resposta


class SimpleUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        caminho = request.path
        request.academia_obj = None
        request.somente_leitura = False
        request.trial_termina_em = None
        request.pix_manual_ativo = False
        request.modulos_ativos = {}

        if caminho.startswith('/plataforma/') or caminho == '/plataforma':
            return HttpResponseNotFound('Pagina nao encontrada.')

        if caminho.startswith(('/api/app/', '/api/acesso/')):
            # APIs sem sessao de navegador: a do aplicativo
            # autentica pelo token Bearer e abre o escopo de
            # tenant do token; a de acesso (catraca/camera)
            # autentica pela chave do conector da academia.
            # Sessao web aberta no mesmo aparelho nao entra
            # nem vaza para elas (e vice-versa). Sem esta
            # isencao, o conector caia no redirect de login e
            # recebia HTML em vez do JSON da decisao.
            request.user = SimpleNamespace(is_authenticated=False)
            resposta = self.get_response(request)
            resposta.headers.setdefault(
                'Permissions-Policy',
                'camera=(), microphone=(), geolocation=()')
            return resposta

        user_id = request.session.get('user_id')
        username = request.session.get('username')
        papel = request.session.get('papel')

        if user_id and username:
            request.user = SimpleNamespace(
                id=user_id, username=username, is_authenticated=True)
            bloqueio_dispositivo = _exigir_dispositivo(
                request, papel)
            if bloqueio_dispositivo is not None:
                return bloqueio_dispositivo
            if papel == PAPEL_DONO_PLATAFORMA:
                # Dono so navega na propria area. Os logins ficam
                # acessiveis para trocar de conta com flush no POST.
                if not (caminho.startswith('/dono/')
                        or caminho.startswith('/bem-vindo/')
                        or caminho.startswith('/confirmar-dispositivo/')
                        or caminho.startswith(('/static/', '/favicon.ico',
                                               '/privacidade/',
                                               '/termos/',
                                               '/healthz/'))
                        or caminho == '/'):
                    return render(request, '403.html', status=403)
            elif papel in ('admin', 'instrutor', 'aluno') \
                    and caminho != '/' \
                    and not caminho.startswith(_LIVRES_BLOQUEIO) \
                    and not caminho.startswith('/dono/'):
                bloqueio = _revalidar_sessao(request)
                if bloqueio is not None:
                    return bloqueio
                if not request.session.get('academia_id'):
                    # Legado sem tenant: padrão histórico ligado.
                    request.pix_manual_ativo = True
                    request.modulos_ativos = {
                        nome: True for nome in _MODULOS_SNAPSHOT}
        else:
            request.user = SimpleNamespace(is_authenticated=False)
            if caminho != '/' and not caminho.startswith(_PUBLICOS):
                if caminho.startswith('/dono/'):
                    return redirect('dono_login')
                return redirect('login')

        resposta = self._despachar(request, papel, user_id)
        resposta.headers.setdefault(
            'Permissions-Policy',
            'camera=(), microphone=(), geolocation=()')
        return resposta

    def _despachar(self, request, papel, user_id):
        caminho = request.path
        if papel in ('admin', 'instrutor', 'aluno') and user_id:
            if request.somente_leitura \
                    and request.method in _METODOS_ESCRITA \
                    and caminho != '/' \
                    and not caminho.startswith(_LIVRES_SOMENTE_LEITURA):
                return _recusa_somente_leitura(request)
            token = tenant.definir(request.session.get('academia_id'))
            try:
                return self.get_response(request)
            finally:
                tenant.restaurar(token)
        return self.get_response(request)


def _resposta_step_up(request, motivo):
    destino = request.get_full_path() if request.method == 'GET' else (
        urlparse(request.headers.get('Referer') or '').path or '/')
    url = reverse('confirmar_dispositivo') + '?next=' + destino
    if request.headers.get('X-Requested-With') == 'fetch' \
            or request.path.startswith(('/notificacoes/', '/pagamento/')):
        return JsonResponse(
            {'error': motivo, 'step_up_url': url}, status=403)
    messages.warning(request, motivo)
    return redirect(url)


def _dono_tem_2fa(request):
    try:
        from ...models_plataforma import DoisFatoresDono
        return DoisFatoresDono.objects.using(
            dispositivos.alias()).filter(
                usuario_id=request.session.get('user_id'),
                ativo=True).exists()
    except Exception:
        return False


def _exigir_dispositivo(request, papel):
    caminho = request.path
    if caminho == '/' or caminho.startswith(_LIVRES_DISPOSITIVO):
        return None
    if papel not in dispositivos.PAPEIS:
        return None
    from django.conf import settings
    if not getattr(settings, 'ERP_VINCULO_DISPOSITIVO_ATIVO', True):
        return None
    estado = dispositivos.avaliar(request)
    if estado == 'revogado':
        request.session.flush()
        if request.headers.get('X-Requested-With') == 'fetch':
            return JsonResponse(
                {'error': 'Sessão encerrada por segurança.'},
                status=403)
        messages.error(
            request,
            'Sua sessão foi encerrada por segurança. Entre novamente.')
        return redirect(
            'dono_login' if papel == PAPEL_DONO_PLATAFORMA else 'login')
    if estado == 'step_up':
        # Dono ainda sem 2FA precisa alcançar a ativação guiada;
        # o gate dela exige senha e rate limit (Pacote 6), e o
        # dashboard redireciona para lá antes do step-up.
        if caminho.startswith('/dono/') and not _dono_tem_2fa(request):
            return None
        return _resposta_step_up(
            request,
            'Confirme que é você para continuar neste dispositivo.')
    # Cancelar o proprio Pix pendente nao e acao sensivel: a regra
    # generica '/cancelar/' prendia o aluno num toast sem saida.
    # Cancelar academia ja cai em '/dono/academias/' acima.
    sensivel = caminho.startswith(_SENSIVEIS_QUALQUER) or (
        request.method in _METODOS_ESCRITA and (
            caminho.startswith(_SENSIVEIS_POST)
            or caminho == '/meus-dados/'))
    if sensivel and not dispositivos.step_up_recente(request):
        return _resposta_step_up(
            request,
            'Confirme sua identidade para esta ação sensível.')
    return None


def _recusa_somente_leitura(request):
    """B04: escrita de dominio recusada no servidor, com motivo."""
    caminho = request.path
    if request.headers.get('X-Requested-With') == 'fetch' \
            or caminho.startswith(('/pagamento/', '/notificacoes/')):
        return JsonResponse(
            {'error': MENSAGEM_SOMENTE_LEITURA}, status=403)
    messages.error(request, MENSAGEM_SOMENTE_LEITURA)
    referer = urlparse(request.headers.get('Referer') or '')
    if referer.path and referer.netloc in (
            '', request.get_host()):
        return redirect(referer.path)
    papel = request.session.get('papel')
    if papel == 'instrutor' and request.session.get('cod_instrutor'):
        return redirect(reverse(
            'dashboard_instrutor',
            kwargs={'cod_instrutor':
                    request.session['cod_instrutor']}))
    if papel == 'aluno' and request.session.get('cod_aluno'):
        return redirect(reverse(
            'perfil',
            kwargs={'cod_aluno': request.session['cod_aluno']}))
    return redirect('dashboard')


def _consulta_com_retry(consulta):
    """Leitura de revalidacao com retry curto em falha transitória."""
    from django.db import InterfaceError, OperationalError, connections
    ultimo = None
    for tentativa in range(3):
        try:
            return consulta()
        except (OperationalError, InterfaceError) as erro:
            ultimo = erro
            try:
                connections[_alias_plataforma()].close()
            except Exception:
                pass
            if tentativa < 2:
                time.sleep(0.05 * (tentativa + 1)
                           + random.uniform(0, 0.05))
    raise ultimo


def _snapshot(request):
    dados = request.session.get('_revalidacao_snapshot') or {}
    if dados.get('academia_id') != request.session.get('academia_id'):
        return None
    if dados.get('user_id') != request.session.get('user_id'):
        return None
    return dados


def _idade_snapshot(request):
    dados = _snapshot(request)
    if not dados:
        return None
    return time.time() - float(dados.get('em') or 0)


def _aplicar_snapshot(request):
    dados = _snapshot(request)
    if not dados:
        return False
    modulos = dados.get('modulos_ativos')
    if not isinstance(modulos, dict):
        # Snapshot antigo só tinha Pix: os demais módulos não
        # herdam o estado dele (M02); fecham até revalidar.
        modulos = {'pix_manual': bool(
            dados.get('pix_manual_ativo', False))}
    modulos = {nome: bool(modulos.get(nome, False))
               for nome in _MODULOS_SNAPSHOT}
    pix = modulos['pix_manual']
    trial = dados.get('trial_termina_em')
    if isinstance(trial, str):
        try:
            trial = datetime.fromisoformat(trial)
        except ValueError:
            trial = None
    from ...models_plataforma import Academia
    academia = Academia(
        id=dados.get('academia_id'),
        nome=dados.get('nome') or request.session.get('academia_nome')
        or 'Sua academia', status=dados.get('status') or 'ativa',
        trial_termina_em=trial)
    academia.modulo_ativo = lambda nome, _m=modulos: bool(_m.get(nome, False))
    request.academia_obj = academia
    request.somente_leitura = bool(dados.get('somente_leitura'))
    request.trial_termina_em = trial
    request.pix_manual_ativo = pix
    request.modulos_ativos = modulos
    return True


def _salvar_snapshot(request, academia):
    request.session['_revalidacao_snapshot'] = {
        'em': time.time(),
        'user_id': request.session.get('user_id'),
        'academia_id': academia.pk,
        'nome': academia.nome,
        'status': academia.status,
        'somente_leitura': bool(request.somente_leitura),
        'trial_termina_em': (
            academia.trial_termina_em.isoformat()
            if academia.trial_termina_em else None),
        'pix_manual_ativo': bool(request.pix_manual_ativo),
        'modulos_ativos': {
            nome: bool(getattr(request, 'modulos_ativos', {})
                       .get(nome, False))
            for nome in _MODULOS_SNAPSHOT},
    }
    request.session.modified = True


def _indisponivel_transitorio(request):
    """503 honesto: falha de conexão não é 403 nem logout."""
    mensagem = ('Não foi possível confirmar o status da sua academia '
                'agora. Tente de novo em alguns instantes.')
    if request.headers.get('X-Requested-With') == 'fetch' \
            or request.path.startswith(('/notificacoes/', '/api/')):
        return JsonResponse({'error': mensagem}, status=503)
    return render(request, 'plataforma/academia_bloqueada.html', {
        'academia_nome': request.session.get('academia_nome')
        or 'Sua academia', 'mensagem': mensagem}, status=503)


def _tolerar_transitorio(request, erro):
    idade = _idade_snapshot(request)
    if request.method in ('GET', 'HEAD') and idade is not None \
            and idade <= _TOLERANCIA_TRANSITORIA_SEGUNDOS \
            and _aplicar_snapshot(request):
        logger.warning('Revalidacao transitoria tolerada (%s)',
                       type(erro).__name__)
        return None
    return _indisponivel_transitorio(request)


def _bloqueio_academia(request):
    """403 com mensagem se a academia do vinculo nao esta operante.

    Consulta a cada pedido do admin vinculado: suspender/cancelar
    na area do dono vale na hora, sem esperar novo login. Falha de
    leitura fecha a porta (nao opera no escuro) com mensagem
    generica; sair continua possivel.
    """
    from django.db import DatabaseError

    from ...models_plataforma import Academia

    academia_id = request.session.get('academia_id')
    try:
        academia = _consulta_com_retry(lambda: Academia.objects.using(_alias_plataforma()).filter(pk=academia_id).first())
    except DatabaseError:
        return _indisponivel_transitorio(request)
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
                  status=403 if academia is not None else 503)


def _alias_plataforma():
    from django.conf import settings

    return 'erp' if 'erp' in settings.DATABASES else 'default'


def _conta_ativa(user_id):
    """True/False, ou None quando nao da para conferir.

    Conta inexistente ou is_active falso fecha a porta. Erro de
    leitura em ambiente sem banco (teste unitario) nao inventa
    bloqueio; em producao o auth_user vive no alias erp.
    """
    from django.contrib.auth import get_user_model
    from django.db import DatabaseError

    try:
        usuario = _consulta_com_retry(lambda: get_user_model().objects.using(_alias_plataforma()).filter(pk=user_id).values('is_active').first())
    except DatabaseError:
        return None
    except Exception as erro:
        if type(erro).__name__ == 'DatabaseOperationForbidden':
            return None
        raise
    if usuario is None:
        return False
    return usuario.get('is_active') is not False


def _revalidar_sessao(request):
    """B03: vinculo/academia/conta revalidados a cada requisicao.

    Admin vinculado sem vinculo ativo para a academia da sessao
    (revogado ao trocar o responsavel ou manualmente na area do
    dono) perde a sessao na hora. Aluno/instrutor de academia
    suspensa/cancelada tambem para. Legado sem academia_id segue
    no escopo nulo, sem alcancar academia vinculada.
    """
    from django.db import DatabaseError

    from ...models_plataforma import Academia, VinculoAcademia

    papel = request.session.get('papel')
    academia_id = request.session.get('academia_id')
    idade = _idade_snapshot(request)
    if academia_id and request.method in ('GET', 'HEAD') \
            and request.path.startswith('/notificacoes/') \
            and idade is not None \
            and idade <= _CACHE_REVALIDACAO_SEGUNDOS \
            and _aplicar_snapshot(request):
        return None
    if _conta_ativa(request.session.get('user_id')) is False:
        request.session.flush()
        return redirect('login')
    if not academia_id:
        return None
    try:
        academia = _consulta_com_retry(
            lambda: Academia.objects.using(_alias_plataforma())
            .filter(pk=academia_id).first())
        vinculo_ativo = True
        if papel == 'admin':
            vinculo_ativo = _consulta_com_retry(
                lambda: VinculoAcademia.objects
                .using(_alias_plataforma())
                .filter(usuario_id=request.session.get('user_id'),
                        academia_id=academia_id,
                        papel='admin', ativo=True).exists())
    except DatabaseError as erro:
        return _tolerar_transitorio(request, erro)
    except Exception as erro:
        if type(erro).__name__ == 'DatabaseOperationForbidden':
            return None
        raise
    if papel == 'admin' and academia is not None and not vinculo_ativo:
        request.session.flush()
        return render(
            request, 'plataforma/academia_bloqueada.html',
            {'academia_nome': academia.nome,
             'mensagem': 'Seu acesso de administrador a esta '
                         'academia foi revogado. Fale com o dono '
                         'da plataforma.'},
            status=403)
    if academia is not None and academia.operante:
        request.academia_obj = academia
        request.somente_leitura = academia.somente_leitura
        request.trial_termina_em = academia.trial_termina_em
        try:
            efetivos = academia.modulos_efetivos()
            request.modulos_ativos = {
                nome: bool(efetivos.get(nome, False))
                for nome in _MODULOS_SNAPSHOT}
        except DatabaseError:
            # M02: flag ilegível fecha todos os módulos da
            # academia vinculada; nunca cobrança no escuro.
            request.modulos_ativos = {
                nome: False for nome in _MODULOS_SNAPSHOT}
        request.pix_manual_ativo = request.modulos_ativos[
            'pix_manual']
        resultado = _revalidar_registro(request, academia)
        if resultado is None:
            _salvar_snapshot(request, academia)
        return resultado
    return _bloqueio_academia(request)


def _revalidar_registro(request, academia):
    """Aluno/instrutor: registro precisa seguir vinculado/ativo.

    So confere com ORM configurado (dominio no alias erp); sem
    ORM, o escopo de tenant e a academia operante ja foram
    conferidos e a view escopa pelo codigo da sessao.
    """
    from ..core import leituras_orm

    if not leituras_orm.orm_configurado():
        return None
    papel = request.session.get('papel')
    if papel not in ('aluno', 'instrutor'):
        return None
    from ...models_espelho import AlunoEspelho, InstrutorEspelho

    modelo, pk, codigo = (
        (AlunoEspelho, 'cod_aluno', request.session.get('cod_aluno'))
        if papel == 'aluno' else
        (InstrutorEspelho, 'cod_instrutor',
         request.session.get('cod_instrutor')))
    # Pre-0006 a coluna academia_id nao existe: pedir so o status
    # e nao comparar academia, senao a consulta falha, o registro
    # vira None e a sessao e derrubada sem motivo.
    try:
        coluna_existe = leituras_orm.coluna_tenant_existe()
    except Exception as erro:
        # H01: introspecção transitória fecha a porta com 503
        # honesto (ou snapshot recente), nunca segue sem tenant.
        from django.db import DatabaseError
        if isinstance(erro, DatabaseError):
            return _tolerar_transitorio(request, erro)
        raise
    campos = ('status', 'academia_id') if coluna_existe else ('status',)
    def consultar():
        return (modelo.objects.using('erp')
                    .filter(**{pk: codigo},
                            id_auth=request.session.get('user_id'))
                    .values(*campos).first()
                    if papel == 'aluno' else
                    modelo.objects.using('erp')
                    .filter(**{pk: codigo},
                            id_auth_id=request.session.get('user_id'))
                    .values(*campos).first())
    try:
        registro = _consulta_com_retry(consultar)
    except Exception as erro:
        from django.db import DatabaseError
        if isinstance(erro, DatabaseError):
            return _tolerar_transitorio(request, erro)
        registro = None
    inativo = (
        registro is None
        or (coluna_existe
            and registro.get('academia_id') != academia.pk)
        or str(registro.get('status')).strip().lower()
        in ('false', 'f', '0', 'inativo', 'inativa'))
    if inativo:
        request.session.flush()
        return redirect('login')
    return None
