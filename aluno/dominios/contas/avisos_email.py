"""Avisos transacionais por e-mail (status do cadastro).

Canal atual: e-mail. WhatsApp e melhoria futura atras de flag,
consentimento e template aprovado (docs/plano-melhorias-
notificacoes.md); nada aqui envia WhatsApp.

Falha de e-mail nunca desfaz a transicao ja gravada nem some em
silencio: retorna (nivel, mensagem) para o popup do admin dizer
que o status mudou e que o aviso ficou pendente, com o motivo.
"""

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from ..core.imagens import enviar_email as send_mail
from django.core.validators import validate_email

from ..core.base import limpar_none
from . import convites

logger = logging.getLogger(__name__)


def _academia_nome(contexto):
    academia = getattr(contexto, 'academia', None)
    return limpar_none(getattr(academia, 'nome', '')) or 'sua academia'


def enviar_aviso_status(contexto, papel, nome, email, ativo,
                        motivo='', origem='administracao',
                        encerrado=False):
    """Avisa aluno/instrutor de inativacao/reativacao por e-mail.

    ``origem`` distingue acao manual da administracao de uma
    futura inativacao automatica (ex.: ``inadimplencia``): a
    trilha de aviso e a mesma, sem inventar cobranca automatica
    agora. Retorna (nivel, mensagem) para a resposta do admin.
    """
    rotulo = 'aluno' if papel == 'aluno' else 'instrutor'
    nome = limpar_none(nome) or rotulo
    email = limpar_none(email).lower()
    academia = _academia_nome(contexto)
    estado = 'reativado' if ativo else 'inativado'
    if encerrado:
        estado = 'encerrado'
    try:
        validate_email(email)
    except ValidationError:
        return 'warning', (
            f'Aviso por e-mail pendente: {rotulo} sem e-mail '
            'válido no cadastro. Avise a pessoa por outro canal.')
    if not convites.email_configurado():
        return 'warning', (
            f'Aviso por e-mail pendente para {email}: e-mail não '
            'configurado. O status foi alterado; avise a pessoa '
            'por outro canal.')
    motivo = limpar_none(motivo)
    if not motivo:
        motivo = (
            'pendência financeira identificada pela academia'
            if origem == 'inadimplencia' else
            'alteração administrativa no seu cadastro')
    if ativo:
        assunto = f'Seu cadastro foi reativado — {academia}'
        corpo = (
            f'Olá, {nome}.\n\n'
            f'Seu cadastro de {rotulo} na academia {academia} '
            'foi reativado e seu acesso voltou a funcionar com '
            'o mesmo usuário e senha.\n\n'
            f'Motivo registrado: {motivo}.\n\n'
            'Se você ainda não criou seu login, use o convite '
            'de primeiro acesso enviado pela academia ou peça '
            'um reenvio à administração.\n\n'
            'ERP Way Systems\n')
    elif encerrado:
        assunto = f'Seu cadastro foi encerrado — {academia}'
        corpo = (
            f'Olá, {nome}.\n\n'
            f'Seu cadastro de {rotulo} na academia {academia} '
            'foi encerrado pela administração e seu acesso '
            'não está mais ativo.\n\n'
            f'Motivo registrado: {motivo}.\n\n'
            'Se isso não era esperado ou se você quer '
            'regularizar sua situação, fale com a administração '
            'da academia.\n\n'
            'ERP Way Systems\n')
    else:
        assunto = f'Seu cadastro foi inativado — {academia}'
        corpo = (
            f'Olá, {nome}.\n\n'
            f'Seu cadastro de {rotulo} na academia {academia} '
            'foi inativado e seu acesso está pausado no '
            'momento. Seus dados e histórico continuam '
            'guardados.\n\n'
            f'Motivo registrado: {motivo}.\n\n'
            'Para regularizar e reativar seu acesso, fale com '
            'a administração da academia'
            + (' ou com seu instrutor' if papel == 'aluno' else '')
            + '. Assim que a situação for resolvida, a '
            'academia reativa seu cadastro e você volta a '
            'entrar com o mesmo usuário e senha.\n\n'
            'ERP Way Systems\n')
    try:
        academia_obj = getattr(contexto, 'academia', None)
        enviados = send_mail(
            subject=assunto, message=corpo,
            from_email=settings.DEFAULT_FROM_EMAIL or None,
            recipient_list=[email], fail_silently=False,
            academia_id=getattr(academia_obj, 'pk', None),
            academia_nome=academia)
    except Exception as erro:
        logger.warning(
            'Aviso de status %s %s falhou (%s)',
            papel, estado, type(erro).__name__)
        return 'warning', (
            f'Aviso por e-mail pendente para {email}: o '
            'servidor de e-mail recusou. O status foi '
            'alterado; avise a pessoa por outro canal.')
    if not enviados:
        return 'warning', (
            f'Aviso por e-mail pendente para {email}: o '
            'servidor de e-mail não confirmou o envio. O '
            'status foi alterado; avise a pessoa por outro '
            'canal.')
    return 'success', (
        f'Aviso de cadastro {estado} enviado por e-mail '
        f'para {email}.')
