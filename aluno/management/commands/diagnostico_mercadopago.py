import json

from django.conf import settings
from django.core.management.base import BaseCommand

from aluno.dominios.pagamentos.mercadopago_diag import diagnosticar_conta


class Command(BaseCommand):
    help = ("Diagnostico somente leitura da conta Mercado Pago (nao cria "
            "pagamento). Saida mascarada, segura para colar no chat.")

    def handle(self, *args, **options):
        resultado = diagnosticar_conta(settings.MERCADO_PAGO_ACCESS_TOKEN)
        self.stdout.write(json.dumps(resultado, ensure_ascii=False, indent=2))
