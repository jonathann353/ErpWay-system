"""Servicos de contas: login da academia e primeiro acesso.

Sem request/template (Fase 3): a view le POST/sessao e traduz
Resultado/ErroDominio. Rate limit, mensagem unica de login,
conta do dono separada e tenant da sessao nao mudam.
"""

import hashlib
import hmac
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import DatabaseError, transaction

from ..core import base, escritas_orm, leituras_orm, tenant
from ..core.base import limpar_none, nome_completo, status_bool
from ..core.servicos import ErroDominio, Resultado
from . import autenticacao, convites

logger = logging.getLogger(__name__)

# Mensagem unica: nao revelar se o usuario existe, se a senha errou
# ou se a conta esta desativada.
LOGIN_ERRO_GENERICO = 'Usuário ou senha inválidos.'
LOGIN_BLOQUEIO = 'Muitas tentativas. Aguarde alguns minutos e tente de novo.'

def _login_chave_tentativas(ip, username):
    ip = ip or 'sem-ip'
    bruto = f"{str(username or '').strip().lower()}|{ip}"
    return 'login-tentativas:' + hashlib.sha256(bruto.encode()).hexdigest()

def _login_bloqueado(ip, username):
    tentativas = cache.get(_login_chave_tentativas(ip, username), 0)
    return tentativas >= max(1, settings.LOGIN_MAX_TENTATIVAS)

def _login_registrar_falha(ip, username):
    chave = _login_chave_tentativas(ip, username)
    janela = max(60, settings.LOGIN_JANELA_SEGUNDOS)
    try:
        cache.incr(chave)
    except ValueError:
        cache.set(chave, 1, timeout=janela)

def _login_limpar_falhas(ip, username):
    cache.delete(_login_chave_tentativas(ip, username))

def _conta_ativa(user):
    """So um falso explicito desativa; null legado nao tranca a conta."""
    valor = user.get('is_active')
    if valor is None:
        return True
    if isinstance(valor, str):
        return valor.strip().lower() not in ('false', 'f', '0', 'nao', 'não')
    return bool(valor)

def _vinculo_admin(user_id):
    """Vinculo admin ativo do usuario, ou None.

    Sem a tabela de vinculo (migration 0004 nao aplicada) ou com
    erro de leitura, devolve None e o login segue o caminho legado
    (superusuario/instrutor/aluno), sem quebrar conta existente.
    """
    from django.db import DatabaseError

    from ..contas import convites as _convites
    from ...models_plataforma import VinculoAcademia

    try:
        return VinculoAcademia.ativo_do_usuario(
            user_id, papel='admin', using=_convites.alias())
    except (DatabaseError, ValueError, TypeError):
        return None

def _academia_operante(academia_id):
    """True sem academia (legado) ou academia trial/ativa."""
    if not academia_id:
        return True
    from ...models_plataforma import Academia

    try:
        academia = (Academia.objects.using(convites.alias())
                    .filter(pk=academia_id).first())
    except DatabaseError:
        return False
    return academia is not None and academia.operante

def _dados_tenant(registro):
    academia_id = (registro or {}).get('academia_id')
    if not academia_id:
        return {}
    dados = {'academia_id': academia_id}
    from ...models_plataforma import Academia

    try:
        academia = (Academia.objects.using(convites.alias())
                    .filter(pk=academia_id).first())
    except DatabaseError:
        academia = None
    if academia is not None:
        dados['academia_nome'] = academia.nome
    return dados

def autenticar(username, password, ip):
    if True:
        username = (username or '').strip()
        password = password or ''

        if _login_bloqueado(ip, username):
            raise ErroDominio(LOGIN_BLOQUEIO, status=429,
                              dados={'limpar_sessao': True})

        try:
            # Buscar usuario: ORM quando configurado, senao Supabase.
            user = leituras_orm.usuario_por_username(
                username,
                lambda: (base.supabase.table("auth_user").select("*")
                         .eq("username", username).execute().data or [{}])[0] or {})

            if user:
                if not _conta_ativa(user):
                    _login_registrar_falha(ip, username)
                    raise ErroDominio(LOGIN_ERRO_GENERICO, status=200,
                                      dados={'limpar_sessao': True})
                stored_password_hash = user['password']

                senha_ok = check_password(password, stored_password_hash)
                if not senha_ok and len(stored_password_hash) == 64:
                    # Hash antigo em SHA-256 puro: confere e migra para hash forte
                    if hmac.compare_digest(
                        hashlib.sha256(password.encode()).hexdigest(),
                        stored_password_hash,
                    ):
                        senha_ok = True
                        novo_hash = make_password(password)
                        escritas_orm.atualizar_senha_usuario(
                            user['id'], novo_hash,
                            lambda: base.supabase.table("auth_user").update(
                                {"password": novo_hash}
                            ).eq("id", user['id']).execute())

                if senha_ok and autenticacao.eh_dono_plataforma(username):
                    # Conta do dono da plataforma e separada: nao entra
                    # pelo login da academia, nem como admin. Mesma
                    # mensagem unica, sem enumerar.
                    _login_registrar_falha(ip, username)
                    raise ErroDominio(LOGIN_ERRO_GENERICO, status=200,
                                      dados={'limpar_sessao': True})

                if senha_ok:
                    # Admin vinculado pelo aceite do convite: conta
                    # comum, sem superusuario, amarrada a academia.
                    # Academia suspensa/cancelada nao opera.
                    vinculo = _vinculo_admin(user['id'])
                    if vinculo is not None:
                        academia = vinculo.academia
                        if not academia.operante:
                            _login_registrar_falha(ip, username)
                            estado = ('suspensa' if academia.status
                                      == 'suspensa' else 'cancelada')
                            raise ErroDominio(
                                f"A academia {academia.nome} "
                                f"está {estado} no momento. "
                                "Fale com o dono da plataforma.",
                                status=200,
                                dados={'limpar_sessao': True})
                        _login_limpar_falhas(ip, username)
                        return Resultado(dados={
                            'sessao': {
                                'username': user['username'],
                                'user_id': user['id'],
                                'papel': 'admin',
                                'academia_id': academia.pk,
                                'academia_nome': academia.nome},
                            'destino': 'dashboard', 'args': ()})

                    _login_limpar_falhas(ip, username)
                    sessao = {'username': user['username'],
                              'user_id': user['id']}

                    # Verifica se é superusuário
                    if user.get('is_superuser', False):
                        sessao['papel'] = 'admin'
                        return Resultado(dados={
                            'sessao': sessao, 'destino': 'dashboard',
                            'args': ()})

                    # Aluno/instrutor: o registro vinculado pelo
                    # ID_auth define codigo e tenant da sessao
                    # (B01). A busca roda SEM escopo de tenant: o
                    # escopo da sessao anterior (legado nulo ou
                    # outra academia) filtraria o registro ja
                    # backfillado e o login diria "nao vinculado".
                    # ID_auth duplicado (mais de um registro ativo
                    # para a conta) e recusado, nunca resolvido
                    # escolhendo o primeiro em silencio.
                    with tenant.sem_escopo():
                        registros_instrutor = (
                            leituras_orm.registros_por_id_auth(
                                'instrutor', user['id'],
                                lambda: base.supabase.table("instrutor")
                                .select("*").eq("ID_auth", user['id'])
                                .execute().data or []))
                        registros_aluno = (
                            leituras_orm.registros_por_id_auth(
                                'aluno', user['id'],
                                lambda: base.supabase.table("aluno")
                                .select("*").eq("ID_auth", user['id'])
                                .execute().data or []))
                    candidatos = [
                        ('instrutor', r) for r in registros_instrutor
                        if r.get('cod_instrutor')
                        and status_bool(r.get('status')) is not False
                    ] + [
                        ('aluno', r) for r in registros_aluno
                        if r.get('cod_aluno')
                        and status_bool(r.get('status')) is not False
                    ]
                    if len(candidatos) > 1:
                        raise ErroDominio(
                            "Sua conta está vinculada a mais de um "
                            "cadastro. Fale com a administração da "
                            "academia para corrigir o vínculo.",
                            dados={'limpar_sessao': True,
                                   'mensagem_redirect': True})
                    if candidatos:
                        papel, registro = candidatos[0]
                        if not _academia_operante(
                                registro.get('academia_id')):
                            raise ErroDominio(
                                'A academia está suspensa ou cancelada '
                                'no momento. Fale com a administração.',
                                status=200,
                                dados={'limpar_sessao': True})
                        sessao['papel'] = papel
                        codigo = registro[
                            'cod_instrutor' if papel == 'instrutor'
                            else 'cod_aluno']
                        sessao['cod_' + papel] = codigo
                        sessao.update(_dados_tenant(registro))
                        return Resultado(dados={
                            'sessao': sessao,
                            'destino': ('dashboard_instrutor'
                                        if papel == 'instrutor'
                                        else 'perfil'),
                            'args': (codigo,)})

                    raise ErroDominio(
                        "Usuário autenticado, mas não vinculado como "
                        "aluno ou instrutor.",
                        dados={'limpar_sessao': True,
                               'mensagem_redirect': True})

                else:
                    _login_registrar_falha(ip, username)
                    raise ErroDominio(LOGIN_ERRO_GENERICO, status=200,
                                      dados={'limpar_sessao': True})
            else:
                _login_registrar_falha(ip, username)
                raise ErroDominio(LOGIN_ERRO_GENERICO, status=200,
                                  dados={'limpar_sessao': True})

        except ErroDominio:
            raise
        except Exception:
            logger.exception('Erro inesperado no login')
            raise ErroDominio(
                'Nao foi possivel entrar agora. Tente de novo em '
                'alguns minutos.', status=200,
                dados={'limpar_sessao': False})

def _ator_usuario(user_id):
    """auth_user do admin, ou None (auditoria/criado_por)."""
    if not user_id:
        return None
    try:
        return (get_user_model().objects.using(convites.alias())
                .filter(pk=user_id).first())
    except (DatabaseError, ValueError, TypeError):
        return None

def _auditar_primeiro_acesso(academia_id, ator_id, username, acao,
                             papel, codigo, detalhes):
    from ...models_plataforma import AuditoriaPlataforma

    try:
        AuditoriaPlataforma.registrar(
            acao, academia_id=academia_id,
            ator=_ator_usuario(ator_id),
            entidade=papel, entidade_id=codigo, detalhes=detalhes,
            ator_rotulo=limpar_none(username))
    except Exception:
        logger.exception('Falha ao auditar %s de %s %s',
                         acao, papel, codigo)

def revogar_convite_primeiro_acesso(academia_id, ator_id, username,
                                    papel, codigo):
    try:
        revogados = convites.revogar_primeiro_acesso(papel, codigo)
    except Exception:
        logger.exception('Falha ao revogar convite de %s %s',
                         papel, codigo)
        return 0
    if revogados:
        _auditar_primeiro_acesso(
            academia_id, ator_id, username,
            'convite_primeiro_acesso_revogado', papel, codigo,
            {'papel': papel})
    return revogados


def revogar_convite_se_mudou(academia_id, ator_id, username, papel,
                             codigo, antes, dados):
    """Troca de e-mail ou inativacao invalida convite pendente."""
    email_antes = limpar_none((antes or {}).get('email')).lower()
    email_novo = limpar_none((dados or {}).get('email')).lower()
    inativou = (dados or {}).get('status') is False
    if (email_novo and email_novo != email_antes) or inativou:
        revogar_convite_primeiro_acesso(
            academia_id, ator_id, username, papel, codigo)

def enviar_convite_primeiro_acesso(contexto, papel, codigo,
                                  email_digitado, base_url,
                                  reutilizar_valido=False):
    """Admin emite/reenvia convite de aluno/instrutor (modal).

    Sem impersonacao: a acao vive na area do admin. O registro
    precisa estar ativo, com e-mail valido e ainda sem login;
    conta existente com o mesmo e-mail nunca e vinculada aqui.
    Sucesso fecha o modal; erro reabre com o e-mail digitado.
    """
    contexto.exigir_escrita()
    coluna = 'cod_aluno' if papel == 'aluno' else 'cod_instrutor'
    rotulo = 'Aluno' if papel == 'aluno' else 'Instrutor'
    registro = base._linha(papel, coluna, codigo)
    email_digitado = (email_digitado or '').strip().lower()
    email = email_digitado or limpar_none(registro.get('email')).lower()
    nome = nome_completo(registro.get('nome'),
                         registro.get('sobrenome'))

    def erro(mensagem):
        raise ErroDominio(mensagem, dados={
            'papel': papel, 'codigo': codigo, 'nome': nome,
            'email': email})

    if not registro:
        return erro(f'{rotulo} não encontrado para convidar.')
    if status_bool(registro.get('status')) is False:
        return erro(f'{rotulo} inativo não recebe convite. '
                    'Reative o cadastro antes.')
    if registro.get('ID_auth'):
        return erro(f'{rotulo} já tem login vinculado. '
                    'Não é preciso convite de primeiro acesso.')
    try:
        validate_email(email)
    except ValidationError:
        return erro('Informe um e-mail válido para enviar o convite.')
    if not convites.primeiro_acesso_disponivel():
        return erro(
            'Convite de aluno/instrutor aguardando a migration 0005 '
            'ser aplicada. Nada foi enviado.')
    if reutilizar_valido:
        pendente = convites.pendente_primeiro_acesso(papel, codigo)
        if (pendente is not None and pendente.esta_valido()
                and pendente.enviado_em
                and pendente.email == email):
            return Resultado(mensagem=(
                f'Convite de primeiro acesso já enviado para {email}. '
                'O link vigente continua valendo; use Reenviar '
                'convite se ele não tiver chegado.'))
    # E-mail corrigido no modal grava no cadastro antes de emitir:
    # o aceite confere o e-mail vigente do registro.
    if email != limpar_none(registro.get('email')).lower():
        try:
            if papel == 'aluno':
                escritas_orm.atualizar_aluno(
                    codigo, {'email': email},
                    lambda dados: base.supabase.table('aluno')
                    .update(dados).eq('cod_aluno', codigo).execute())
            else:
                escritas_orm.atualizar_instrutor(
                    codigo, {'email': email},
                    lambda dados: base.supabase.table('instrutor')
                    .update(dados).eq('cod_instrutor', codigo)
                    .execute())
        except Exception:
            logger.exception('Erro ao corrigir e-mail de %s %s',
                             papel, codigo)
            return erro('Não foi possível salvar o e-mail agora. '
                        'Confira e tente de novo.')
    try:
        with transaction.atomic(using=convites.alias()):
            convite, token, era_reenvio = \
                convites.emitir_primeiro_acesso(
                    papel, codigo, nome, email,
                    criado_por=_ator_usuario(contexto.usuario_id))
            _auditar_primeiro_acesso(
                contexto.academia_id, contexto.usuario_id,
                contexto.username,
                'convite_primeiro_acesso_reemitido' if era_reenvio
                else 'convite_primeiro_acesso_criado',
                papel, codigo, {'email': email, 'papel': papel})
    except Exception:
        logger.exception('Erro ao emitir convite de %s %s',
                         papel, codigo)
        return erro('Não foi possível emitir o convite agora. '
                    'Tente de novo em alguns minutos.')
    enviado, motivo = convites.tentar_enviar_primeiro_acesso(
        base_url, convite, token)
    if enviado:
        _auditar_primeiro_acesso(
            contexto.academia_id, contexto.usuario_id,
            contexto.username, 'convite_primeiro_acesso_enviado', papel, codigo,
            {'email': email, 'papel': papel})
        return Resultado(mensagem=(
            f'Convite de primeiro acesso enviado para {email}. '
            'O link vale por 7 dias e é de uso único.'))
    else:
        _auditar_primeiro_acesso(
            contexto.academia_id, contexto.usuario_id,
            contexto.username, 'convite_primeiro_acesso_envio_falhou', papel,
            codigo, {'email': email, 'papel': papel, 'motivo': motivo})
        rotulo_motivo = convites.MOTIVOS_ROTULOS.get(
            motivo, 'envio pendente')
        return Resultado(mensagem=(
            f'Convite criado para {email}, mas {rotulo_motivo}. '
            'Reenvie quando estiver configurado; o link anterior '
            'deixa de valer a cada reenvio.'),
            dados={'nivel': 'warning'})


def enviar_convite_automatico(contexto, papel, codigo, email=None,
                              ativo=None):
    """Convite automatico pos-cadastro/edicao, sem desfazer o salvo.

    Retorna (nivel, mensagem): 'success' quando o e-mail saiu (ou
    ja havia convite valido enviado) e 'warning' com o motivo
    quando ficou pendente -- SMTP, e-mail ausente/invalido,
    inativo ou login ja vinculado. Nunca levanta: cadastro salvo
    com convite pendente e sucesso parcial declarado, nao erro
    silencioso nem rollback do cadastro.
    """
    if ativo is False:
        rotulo = 'Aluno' if papel == 'aluno' else 'Instrutor'
        return 'warning', (
            f'Convite de primeiro acesso pendente: {rotulo} '
            'inativo não recebe convite. Reative o cadastro e '
            'use o botão Convite na lista.')
    if email is not None and not limpar_none(email):
        return 'warning', (
            'Convite de primeiro acesso pendente: cadastro sem '
            'e-mail. Informe o e-mail e use o botão Convite na '
            'lista para enviar.')
    try:
        resultado = enviar_convite_primeiro_acesso(
            contexto, papel, codigo, email or '',
            getattr(contexto, 'base_url', ''),
            reutilizar_valido=True)
    except ErroDominio as erro:
        return 'warning', (
            f'Convite de primeiro acesso pendente: {erro.mensagem} '
            'Use o botão Convite na lista para enviar quando '
            'estiver resolvido.')
    except Exception:
        logger.exception(
            'Falha inesperada no convite automatico de %s %s',
            papel, codigo)
        return 'warning', (
            'Convite de primeiro acesso pendente: falha inesperada '
            'ao emitir. Use o botão Convite na lista para tentar '
            'de novo.')
    return resultado.dados.get('nivel', 'success'), resultado.mensagem
