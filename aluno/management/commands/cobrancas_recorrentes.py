"""Ciclo das recorrências: enviar cobrança e espelhar falhas.

Rodar diariamente (cron do servidor): para cada academia com
Pix Automático ativo, envia a cobrança do ciclo que vence em
até 10 dias; e sincroniza o estado das assinaturas no provedor
(cartão recorrente cobra sozinho no Mercado Pago; aqui só
espelha sucesso/falha para inadimplência e aviso).
"""

from django.core.management.base import BaseCommand

from aluno.dominios.pagamentos import servicos_metodos
from aluno.models_plataforma import Academia


class Command(BaseCommand):
    help = "Envia cobranças Pix Automático e sincroniza recorrências."

    def handle(self, *args, **opcoes):
        total_envios = 0
        total_mudancas = 0
        for academia in Academia.objects.using("erp").all():
            try:
                total_envios += (
                    servicos_metodos.gerar_cobrancas_pix_automatico(
                        academia.pk))
            except Exception as erro:
                self.stderr.write(
                    f"academia {academia.pk}: pix automatico "
                    f"nao enviado ({erro})")
            try:
                total_mudancas += (
                    servicos_metodos.sincronizar_assinaturas(
                        academia.pk))
            except Exception as erro:
                self.stderr.write(
                    f"academia {academia.pk}: sincronizacao "
                    f"falhou ({erro})")
        self.stdout.write(
            f"cobrancas_pix_automatico_enviadas={total_envios} "
            f"assinaturas_atualizadas={total_mudancas}")
