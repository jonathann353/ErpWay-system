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
from ..core.imagens import enviar_email as send_mail
from django.db import DatabaseError, connections
from django.urls import reverse
from django.utils import timezone

from ..core import schema, tenant
from ...models_plataforma import ConviteAcademia, ConvitePrimeiroAcesso

logger = logging.getLogger(__name__)

CONVITE_DIAS = 7
TABELA_VINCULO = "plataforma_vinculo_academia"
TABELA_PRIMEIRO_ACESSO = "plataforma_convite_primeiro_acesso"

MOTIVO_SMTP_NAO_CONFIGURADO = "smtp_nao_configurado"
MOTIVO_MIGRATION_PENDENTE = "migration_0004_pendente"
MOTIVO_FALHA_ENVIO = "falha_no_envio"
MOTIVO_MIGRATION_0005_PENDENTE = "migration_0005_pendente"

MOTIVOS_ROTULOS = {
    MOTIVO_SMTP_NAO_CONFIGURADO:
        "envio pendente: e-mail não configurado",
    MOTIVO_MIGRATION_PENDENTE:
        "envio pendente: aguardando a migration 0004 "
        "(vínculo do responsável)",
    MOTIVO_FALHA_ENVIO:
        "envio pendente: o servidor de e-mail recusou; "
        "reenvie para tentar de novo",
    MOTIVO_MIGRATION_0005_PENDENTE:
        "envio pendente: aguardando a migration 0005 "
        "(convite de aluno/instrutor)",
}


def alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def _tabela_disponivel(nome):
    return schema.tabelas_disponiveis(alias(), (nome,))


def vinculo_disponivel():
    """True somente com a tabela de vinculo (migration 0004)."""
    return _tabela_disponivel(TABELA_VINCULO)


def primeiro_acesso_disponivel():
    """True somente com a tabela do convite aluno/instrutor (0005)."""
    return _tabela_disponivel(TABELA_PRIMEIRO_ACESSO)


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
    if backend.endswith("GmailApiEmailBackend"):
        return all(getattr(settings, nome, "") for nome in (
            "ERP_GMAIL_CLIENT_ID", "ERP_GMAIL_CLIENT_SECRET",
            "ERP_GMAIL_REFRESH_TOKEN"))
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


def _link_absoluto(base_ou_request, caminho):
    """URL absoluta sem exigir request (Fase 3).

    Aceita a base explicita (string) que a view monta ou, por
    compatibilidade, o request antigo. ERP_BASE_URL continua
    mandando quando configurada.
    """
    base = getattr(settings, "ERP_BASE_URL", "") or ""
    if base:
        return base + caminho
    if hasattr(base_ou_request, "build_absolute_uri"):
        return base_ou_request.build_absolute_uri(caminho)
    return (base_ou_request or "") + caminho


def link_aceite(base_ou_request, token):
    return _link_absoluto(
        base_ou_request, reverse("convite_aceitar", args=[token]))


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


def tentar_enviar(base_ou_request, academia, convite, token):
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
            message=_corpo_email(
                academia, link_aceite(base_ou_request, token)),
            from_email=settings.DEFAULT_FROM_EMAIL or None,
            recipient_list=[convite.email],
            fail_silently=False,
            academia_id=academia.pk, academia_nome=academia.nome,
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


# --- Convite de primeiro acesso de aluno/instrutor (B02) ----------
# Mesmo padrao do convite do responsavel: token cru so no link do
# e-mail, hash no banco, uso unico, 7 dias, reenvio revoga o
# anterior e envio honesto sem SMTP/migration.

PAPEIS_PRIMEIRO_ACESSO = ("aluno", "instrutor")


def motivo_primeiro_acesso_pendente():
    """Codigo do motivo atual, ou '' se da para enviar agora."""
    if not primeiro_acesso_disponivel():
        return MOTIVO_MIGRATION_0005_PENDENTE
    if not email_configurado():
        return MOTIVO_SMTP_NAO_CONFIGURADO
    return ""


def _escopo_primeiro_acesso(consulta):
    if tenant.ativo():
        return consulta.filter(academia_id=tenant.academia_id())
    return consulta


def pendente_primeiro_acesso(papel, cod_registro):
    return (_escopo_primeiro_acesso(ConvitePrimeiroAcesso.objects)
            .filter(papel=papel, cod_registro=cod_registro,
                    status=ConvitePrimeiroAcesso.Status.PENDENTE)
            .order_by("-criado_em").first())


def emitir_primeiro_acesso(papel, cod_registro, nome, email,
                           criado_por=None):
    """Revoga pendentes do registro e emite novo.

    Retorna (convite, token, era_reenvio). Deve rodar dentro da
    transacao de quem chamou; o e-mail sai depois do commit.
    """
    pendentes = list(_escopo_primeiro_acesso(
        ConvitePrimeiroAcesso.objects).filter(
        papel=papel, cod_registro=cod_registro,
        status=ConvitePrimeiroAcesso.Status.PENDENTE))
    for pendente in pendentes:
        pendente.revogar()
    convite, token = ConvitePrimeiroAcesso.emitir(
        papel, cod_registro, nome, email,
        dias_validade=CONVITE_DIAS, criado_por=criado_por,
        academia_id=tenant.academia_id() if tenant.ativo() else None)
    return convite, token, bool(pendentes)


def revogar_primeiro_acesso(papel, cod_registro):
    """Revoga pendentes do registro; retorna quantos foram.

    Troca de e-mail, inativacao e exclusao chamam isto: convite
    emitido para um estado que nao existe mais nao pode valer.
    Sem a tabela (0005 nao aplicada), nao ha convite para revogar.
    """
    if not primeiro_acesso_disponivel():
        return 0
    revogados = 0
    for pendente in _escopo_primeiro_acesso(
            ConvitePrimeiroAcesso.objects).filter(
            papel=papel, cod_registro=cod_registro,
            status=ConvitePrimeiroAcesso.Status.PENDENTE):
        pendente.revogar()
        revogados += 1
    return revogados


def link_primeiro_acesso(base_ou_request, token):
    return _link_absoluto(
        base_ou_request,
        reverse("convite_primeiro_acesso_aceitar", args=[token]))


def _corpo_email_primeiro_acesso(convite, link):
    nome = convite.nome or "aluno(a)"
    papel = "aluno" if convite.papel == "aluno" else "instrutor"
    return (
        f"Olá, {nome}.\n\n"
        f"A administração da academia cadastrou você como {papel} "
        "no ERP Way Systems e convidou você para o primeiro "
        "acesso.\n\n"
        "Para criar seu usuário e sua senha, abra o link abaixo "
        f"em até {CONVITE_DIAS} dias:\n\n"
        f"{link}\n\n"
        "O link é pessoal e de uso único: depois de aceitar, ele "
        "deixa de funcionar. Se você não esperava este convite, "
        "ignore este e-mail e avise a academia.\n\n"
        "ERP Way Systems\n"
    )


def tentar_enviar_primeiro_acesso(base_ou_request, convite, token):
    """Tenta enviar; retorna (enviado, codigo_do_motivo)."""
    motivo = motivo_primeiro_acesso_pendente()
    if motivo:
        return False, motivo
    try:
        enviados = send_mail(
            subject="Primeiro acesso ao ERP Way Systems",
            message=_corpo_email_primeiro_acesso(
                convite, link_primeiro_acesso(base_ou_request, token)),
            from_email=settings.DEFAULT_FROM_EMAIL or None,
            recipient_list=[convite.email],
            fail_silently=False,
            academia_id=convite.academia_id,
            academia_nome=(
                convite.academia.nome
                if convite.academia_id and convite.academia
                else ""),
        )
    except Exception as erro:
        logger.warning(
            "Envio do convite de primeiro acesso %s %s falhou (%s)",
            convite.papel, convite.cod_registro, type(erro).__name__)
        return False, MOTIVO_FALHA_ENVIO
    if not enviados:
        return False, MOTIVO_FALHA_ENVIO
    convite.enviado_em = timezone.now()
    convite.save(update_fields=["enviado_em"])
    return True, ""


def estados_primeiro_acesso():
    """Mapa (papel, codigo) -> rotulo visivel do convite atual.

    So o pendente mais recente interessa ao admin: enviado (com
    data do envio), pendente de envio ou expirado. Sem tabela
    0005, mapa vazio e a tela nao inventa estado.
    """
    if not primeiro_acesso_disponivel():
        return {}
    estados = {}
    consulta = (_escopo_primeiro_acesso(ConvitePrimeiroAcesso.objects)
                .order_by('-criado_em'))
    for convite in consulta:
        chave = (convite.papel, convite.cod_registro)
        if chave in estados:
            continue
        if convite.status == ConvitePrimeiroAcesso.Status.ACEITO:
            rotulo, classe = 'Convite aceito', 'ativo'
        elif convite.status != ConvitePrimeiroAcesso.Status.PENDENTE:
            continue
        elif not convite.esta_valido():
            rotulo, classe = 'Convite expirado', 'inativo'
        elif convite.enviado_em:
            rotulo, classe = 'Convite enviado', 'ativo'
        else:
            rotulo, classe = 'Convite pendente de envio', ''
        estados[chave] = {'rotulo': rotulo, 'classe': classe,
                          'email': convite.email}
    return estados
