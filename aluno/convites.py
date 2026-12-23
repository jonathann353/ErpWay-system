"""Convite de primeiro acesso: emissao e envio por e-mail.

O token cru so existe no link do e-mail. No banco fica apenas o
hash (``ConviteAcademia.token_hash``); token nunca vai para log,
auditoria ou tela do dono.

Envio honesto: sem SMTP configurado, sem a tabela de vinculo
(migration ``0004``) aplicada ou com falha do servidor de e-mail,
o convite fica pendente com o motivo -- nunca "enviado" fingido.
Reenviar revoga o pendente anterior e emite token novo: o link
antigo deixa de funcionar na hora.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import DatabaseError, connections
from django.urls import reverse
from django.utils import timezone

from .models_plataforma import ConviteAcademia

logger = logging.getLogger(__name__)

CONVITE_DIAS = 7
TABELA_VINCULO = "plataforma_vinculo_academia"

MOTIVO_SMTP_NAO_CONFIGURADO = "smtp_nao_configurado"
MOTIVO_MIGRATION_PENDENTE = "migration_0004_pendente"
MOTIVO_FALHA_ENVIO = "falha_no_envio"

MOTIVOS_ROTULOS = {
    MOTIVO_SMTP_NAO_CONFIGURADO:
        "envio pendente: SMTP não configurado",
    MOTIVO_MIGRATION_PENDENTE:
        "envio pendente: aguardando a migration 0004 "
        "(vínculo do responsável)",
    MOTIVO_FALHA_ENVIO:
        "envio pendente: o servidor de e-mail recusou; "
        "reenvie para tentar de novo",
}


def alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def vinculo_disponivel():
    """True somente com a tabela de vinculo (migration 0004)."""
    try:
        with connections[alias()].cursor() as cursor:
            tabelas = set(connections[alias()].introspection
                          .table_names(cursor))
    except DatabaseError:
        return False
    return TABELA_VINCULO in tabelas


def email_configurado():
    """SMTP pronto para tentar enviar (sem revelar segredo)."""
    backend = getattr(settings, "EMAIL_BACKEND", "") or ""
    if not getattr(settings, "DEFAULT_FROM_EMAIL", ""):
        return False
    if backend.endswith(("console.EmailBackend",
                         "locmem.EmailBackend")):
        # Teste local/suite: o "envio" nao sai da maquina, mas o
        # remetente precisa estar configurado de proposito.
        return True
    if backend.endswith("smtp.EmailBackend"):
        if not getattr(settings, "EMAIL_HOST", ""):
            return False
        # Usuario sem senha e configuracao pela metade: nao tenta.
        if getattr(settings, "EMAIL_HOST_USER", "") and not getattr(
                settings, "EMAIL_HOST_PASSWORD", ""):
            return False
    return True


def motivo_envio_pendente():
    """Codigo do motivo atual, ou '' se da para enviar agora."""
    if not vinculo_disponivel():
        return MOTIVO_MIGRATION_PENDENTE
    if not email_configurado():
        return MOTIVO_SMTP_NAO_CONFIGURADO
    return ""


def emitir(academia, criado_por=None):
    """Revoga pendentes e emite convite novo. Retorna (convite, token).

    Deve rodar dentro da transacao de quem chamou; o envio do
    e-mail acontece depois do commit (``tentar_enviar``), para o
    link nunca apontar para convite que sofreu rollback.
    """
    pendentes = ConviteAcademia.objects.filter(
        academia=academia, status=ConviteAcademia.Status.PENDENTE)
    for pendente in pendentes:
        pendente.revogar()
    return ConviteAcademia.emitir(
        academia, academia.email_responsavel, papel="admin",
        dias_validade=CONVITE_DIAS, criado_por=criado_por)


def link_aceite(request, token):
    caminho = reverse("convite_aceitar", args=[token])
    base = getattr(settings, "ERP_BASE_URL", "") or ""
    if base:
        return base + caminho
    return request.build_absolute_uri(caminho)


def _corpo_email(academia, link):
    responsavel = academia.nome_responsavel or "responsável"
    return (
        f"Olá, {responsavel}.\n\n"
        f"A academia {academia.nome} já está pronta no ERP Way "
        "Systems e você foi convidado(a) a assumir a administração "
        "dela como admin.\n\n"
        "Para criar seu usuário e sua senha de primeiro acesso, "
        f"abra o link abaixo em até {CONVITE_DIAS} dias:\n\n"
        f"{link}\n\n"
        "O link é pessoal e de uso único: depois de aceitar, ele "
        "deixa de funcionar. Se você não esperava este convite, "
        "ignore este e-mail.\n\n"
        "ERP Way Systems\n"
    )


def tentar_enviar(request, academia, convite, token):
    """Tenta enviar; retorna (enviado, codigo_do_motivo).

    Sucesso carimba ``enviado_em``. Falha nao levanta excecao nem
    expoe token/senha: o motivo volta como codigo para a tela e
    para a auditoria, e o detalhe tecnico fica so no log do
    servidor (classe do erro, sem o link).
    """
    motivo = motivo_envio_pendente()
    if motivo:
        return False, motivo
    try:
        enviados = send_mail(
            subject=f"Primeiro acesso: {academia.nome} no ERP Way Systems",
            message=_corpo_email(academia, link_aceite(request, token)),
            from_email=settings.DEFAULT_FROM_EMAIL or None,
            recipient_list=[convite.email],
            fail_silently=False,
        )
    except Exception as erro:
        logger.warning(
            "Envio do convite da academia %s falhou (%s)",
            academia.pk, type(erro).__name__)
        return False, MOTIVO_FALHA_ENVIO
    if not enviados:
        return False, MOTIVO_FALHA_ENVIO
    convite.enviado_em = timezone.now()
    convite.save(update_fields=["enviado_em"])
    return True, ""
