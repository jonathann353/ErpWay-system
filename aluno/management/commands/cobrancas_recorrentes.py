"""Ciclo das recorrências: cobrar, enviar e espelhar falhas.

Rodar diariamente (cron do servidor): para cada academia,
envia a cobrança Pix Automático do ciclo que vence em até 10
dias, sincroniza o estado das assinaturas no provedor e cobra
na hora, pelo cartão salvo, o ciclo de cartão já vencido que
o Mercado Pago ainda não gerou. Mesmo caminho do botão
"Disparar cobrança automática agora" do Financeiro.
"""

from django.core.management.base import BaseCommand

from aluno.dominios.pagamentos import servicos_metodos
from aluno.models_plataforma import Academia


class Command(BaseCommand):
    help = ("Envia Pix Automático, cobra cartão vencido e "
            "sincroniza recorrências.")

    def handle(self, *args, **opcoes):
        total = {"pix_enviadas": 0, "assinaturas_atualizadas": 0,
                 "cartao_cobradas": 0, "cartao_recusadas": 0}
        for academia in Academia.objects.using("erp").all():
            try:
                resultado = servicos_metodos. \
                    disparar_cobrancas_automaticas(academia.pk)
            except Exception as erro:
                self.stderr.write(
                    f"academia {academia.pk}: ciclo falhou "
                    f"({erro})")
                continue
            for chave in total:
                total[chave] += resultado.get(chave, 0)
            for erro in resultado["erros"]:
                self.stderr.write(
                    f"academia {academia.pk}: {erro}")
        self.stdout.write(
            "cobrancas_pix_automatico_enviadas="
            f"{total['pix_enviadas']} "
            "cartao_cobradas_agora="
            f"{total['cartao_cobradas']} "
            "cartao_recusadas="
            f"{total['cartao_recusadas']} "
            "assinaturas_atualizadas="
            f"{total['assinaturas_atualizadas']}")
