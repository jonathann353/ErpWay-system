"""Retencao/expurgo (Fase 6): dry-run por padrao.

Lista candidatos a expurgo pelos prazos configuraveis
(ERP_RETENCAO_*_DIAS) sem apagar nada. Exclusao somente com
--aplicar explicito, e mesmo assim nunca apaga auditoria,
consentimento ou solicitacao do titular: esses sao prova e
ficam retidos (contados no relatorio para revisao juridica).
Saida so com contagens, sem dado pessoal.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from aluno.dominios.core import lgpd
from aluno.models_espelho import NotificacaoEspelho
from aluno.models_plataforma import (
    AuditoriaPlataforma,
    ConsentimentoTitular,
    ConviteAcademia,
    ConvitePrimeiroAcesso,
    SolicitacaoTitular,
)


class Command(BaseCommand):
    help = ("Candidatos a expurgo por retencao (dry-run; "
            "--aplicar exclui convites/notificacoes vencidos)")

    def add_arguments(self, parser):
        parser.add_argument(
            "--aplicar", action="store_true",
            help="Exclui de verdade os candidatos elegiveis. "
                 "Sem esta flag, nada e apagado.")

    def handle(self, *args, **opcoes):
        aplicar = opcoes["aplicar"]
        uso = lgpd.alias()
        agora = timezone.now()
        limite_convites = agora - timedelta(
            days=settings.ERP_RETENCAO_CONVITES_DIAS)
        limite_notificacoes = agora - timedelta(
            days=settings.ERP_RETENCAO_NOTIFICACOES_DIAS)
        limite_auditoria = agora - timedelta(
            days=settings.ERP_RETENCAO_AUDITORIA_DIAS)

        convites_academia = ConviteAcademia.objects.using(
            uso).filter(
                status__in=[
                    ConviteAcademia.Status.EXPIRADO,
                    ConviteAcademia.Status.REVOGADO],
                expira_em__lt=limite_convites)
        convites_acesso = ConvitePrimeiroAcesso.objects.using(
            uso).filter(
                status__in=[
                    ConvitePrimeiroAcesso.Status.EXPIRADO,
                    ConvitePrimeiroAcesso.Status.REVOGADO],
                expira_em__lt=limite_convites)
        notificacoes = NotificacaoEspelho.objects.using(
            uso).filter(lida=True,
                        criado_em__lt=limite_notificacoes)
        auditoria_antiga = AuditoriaPlataforma.objects.using(
            uso).filter(criado_em__lt=limite_auditoria)

        contagens = {
            "convites_academia_vencidos":
                convites_academia.count(),
            "convites_primeiro_acesso_vencidos":
                convites_acesso.count(),
            "notificacoes_lidas_antigas":
                notificacoes.count(),
            "auditoria_alem_do_prazo_retida":
                auditoria_antiga.count(),
        }
        if lgpd.tabelas_disponiveis():
            contagens["consentimentos_retidos"] = \
                ConsentimentoTitular.objects.using(uso).count()
            contagens["solicitacoes_titular_retidas"] = \
                SolicitacaoTitular.objects.using(uso).count()
        else:
            self.stdout.write(
                "Tabelas LGPD aguardam a migration 0009; "
                "consentimento/solicitacao nao contados.")
        for nome, total in contagens.items():
            self.stdout.write(f"{nome}: {total}")

        if not aplicar:
            self.stdout.write(
                "Dry-run: nada foi apagado. Para expurgar os "
                "candidatos elegiveis, rode de novo com "
                "--aplicar (auditoria/consentimento/"
                "solicitacao nunca sao apagados aqui).")
            return
        apagados = 0
        for consulta in (convites_academia, convites_acesso,
                         notificacoes):
            total, _ = consulta.delete()
            apagados += total
        self.stdout.write(
            f"Expurgo aplicado: {apagados} registro(s) "
            "apagado(s). Auditoria, consentimento e "
            "solicitacao do titular foram retidos.")
