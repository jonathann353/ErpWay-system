"""Retencao/expurgo LGPD: dry-run por padrao.

Lista candidatos pelos prazos configuraveis
(ERP_RETENCAO_*_DIAS) sem apagar nada. Com --aplicar explicito,
numa transacao so: apaga convites terminais e notificacoes
lidas vencidos; limpa texto sensivel de conferencia validada,
solicitacao decidida e lote de importacao antigos. Nunca apaga
auditoria, consentimento ou solicitacao do titular: sao prova
retida para revisao juridica, contados no relatorio. Saida so
com contagens, sem dado pessoal.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from aluno.dominios.core import dispositivos, lgpd
from aluno.models_espelho import NotificacaoEspelho
from aluno.models_plataforma import (
    AuditoriaPlataforma,
    ConferenciaCadastro,
    ConsentimentoTitular,
    ConviteAcademia,
    ConvitePrimeiroAcesso,
    DispositivoConfiavel,
    ItemImportacao,
    LoteImportacao,
    SolicitacaoTitular,
)


def _dias(nome, padrao):
    try:
        return max(1, int(getattr(settings, nome, padrao)))
    except (TypeError, ValueError):
        return padrao


class Command(BaseCommand):
    help = ("Candidatos a expurgo por retencao (dry-run; "
            "--aplicar exclui/limpa os elegiveis)")

    def add_arguments(self, parser):
        parser.add_argument(
            "--aplicar", action="store_true",
            help="Aplica de verdade. Sem esta flag, nada muda.")

    def handle(self, *args, **opcoes):
        aplicar = opcoes["aplicar"]
        uso = lgpd.alias()
        agora = timezone.now()
        limite_convites = agora - timedelta(days=_dias(
            "ERP_RETENCAO_CONVITES_DIAS", 365))
        limite_notificacoes = agora - timedelta(days=_dias(
            "ERP_RETENCAO_NOTIFICACOES_DIAS", 180))
        limite_auditoria = agora - timedelta(days=_dias(
            "ERP_RETENCAO_AUDITORIA_DIAS", 1825))
        limite_solicitacoes = agora - timedelta(days=_dias(
            "ERP_RETENCAO_SOLICITACOES_DIAS", 1825))
        limite_importacoes = agora - timedelta(days=_dias(
            "ERP_RETENCAO_IMPORTACOES_DIAS", 1825))

        terminais_academia = [
            ConviteAcademia.Status.ACEITO,
            ConviteAcademia.Status.EXPIRADO,
            ConviteAcademia.Status.REVOGADO]
        terminais_acesso = [
            ConvitePrimeiroAcesso.Status.ACEITO,
            ConvitePrimeiroAcesso.Status.EXPIRADO,
            ConvitePrimeiroAcesso.Status.REVOGADO]
        convites_academia = ConviteAcademia.objects.using(
            uso).filter(status__in=terminais_academia,
                        expira_em__lt=limite_convites)
        convites_acesso = ConvitePrimeiroAcesso.objects.using(
            uso).filter(status__in=terminais_acesso,
                        expira_em__lt=limite_convites)
        notificacoes = NotificacaoEspelho.objects.using(
            uso).filter(lida=True,
                        criado_em__lt=limite_notificacoes)
        auditoria_antiga = AuditoriaPlataforma.objects.using(
            uso).filter(criado_em__lt=limite_auditoria)
        conferencias = ConferenciaCadastro.objects.using(
            uso).filter(
                estado=ConferenciaCadastro.Estado.VALIDADO,
                atualizado_em__lt=limite_convites).filter(
                    Q(documento_pendente__gt="")
                    | Q(telefone_pendente__gt="")
                    | Q(email_pendente__gt="")
                    | Q(divergencia__gt=""))
        lotes = LoteImportacao.objects.using(uso).filter(
            criado_em__lt=limite_importacoes).filter(
                Q(nome_arquivo__gt="") | Q(ator_rotulo__gt="")
                | ~Q(conferencia={}))
        itens = ItemImportacao.objects.using(uso).filter(
            lote__criado_em__lt=limite_importacoes).exclude(
                dados_iniciais={})

        dispositivos_vencidos = None
        if dispositivos.disponivel():
            limite_dispositivos = agora - timedelta(days=_dias(
                "ERP_RETENCAO_DISPOSITIVOS_DIAS", 180))
            dispositivos_vencidos = DispositivoConfiavel.objects.using(
                uso).filter(
                    Q(expira_em__lt=agora)
                    | Q(revogado_em__lt=limite_dispositivos)
                    | Q(ultimo_uso_em__lt=limite_dispositivos))
        contagens = {
            "convites_academia_vencidos":
                convites_academia.count(),
            "convites_primeiro_acesso_vencidos":
                convites_acesso.count(),
            "notificacoes_lidas_antigas":
                notificacoes.count(),
            "conferencias_validadas_para_limpar":
                conferencias.count(),
            "lotes_importacao_para_limpar": lotes.count(),
            "itens_importacao_para_limpar": itens.count(),
            "auditoria_alem_do_prazo_retida":
                auditoria_antiga.count(),
            "dispositivos_vencidos":
                dispositivos_vencidos.count()
                if dispositivos_vencidos is not None else 0,
        }
        solicitacoes_antigas = None
        if lgpd.tabelas_disponiveis():
            contagens["consentimentos_retidos"] = \
                ConsentimentoTitular.objects.using(uso).count()
            contagens["solicitacoes_titular_retidas"] = \
                SolicitacaoTitular.objects.using(uso).count()
            pendentes = SolicitacaoTitular.objects.using(
                uso).filter(
                    status=SolicitacaoTitular.Status.PENDENTE)
            contagens["solicitacoes_pendentes_vencidas"] = sum(
                1 for pedido in pendentes
                if lgpd.solicitacao_vencida(pedido, agora))
            solicitacoes_antigas = SolicitacaoTitular.objects.using(
                uso).filter(
                    status__in=[
                        SolicitacaoTitular.Status.CONCLUIDA,
                        SolicitacaoTitular.Status.RECUSADA],
                    decidido_em__lt=limite_solicitacoes).filter(
                        Q(motivo__gt="")
                        | Q(decisao_motivo__gt="")
                        | Q(solicitante__isnull=False))
            contagens["solicitacoes_decididas_para_limpar"] = \
                solicitacoes_antigas.count()
        else:
            self.stdout.write(
                "Tabelas LGPD aguardam a migration 0009; "
                "consentimento/solicitacao nao contados.")
        for nome, total in contagens.items():
            self.stdout.write(f"{nome}: {total}")

        if not aplicar:
            self.stdout.write(
                "Dry-run: nada foi apagado. Para aplicar, rode "
                "de novo com --aplicar (auditoria/consentimento/"
                "solicitacao nunca sao apagados aqui).")
            return
        with transaction.atomic(using=uso):
            apagados = 0
            consultas = [convites_academia, convites_acesso,
                         notificacoes]
            if dispositivos_vencidos is not None:
                consultas.append(dispositivos_vencidos)
            for consulta in consultas:
                total, _ = consulta.delete()
                apagados += total
            limpos = conferencias.update(
                documento_pendente="", telefone_pendente="",
                email_pendente="", divergencia="",
                campos_pendentes=[])
            limpos += lotes.update(
                nome_arquivo="", ator_rotulo="", conferencia={})
            limpos += itens.update(dados_iniciais={})
            if solicitacoes_antigas is not None:
                limpos += solicitacoes_antigas.update(
                    motivo="", decisao_motivo="", solicitante=None)
        self.stdout.write(
            f"Expurgo aplicado: {apagados} registro(s) "
            f"apagado(s), {limpos} limpo(s). Auditoria, "
            "consentimento e solicitacao do titular foram "
            "retidos.")
