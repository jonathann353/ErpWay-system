# Anti-reuso do TOTP do dono (M04): ultimo passo aceito gravado,
# codigo repetido na janela de +-1 passo e recusado. Aplicar e
# passo separado: backup conferido, plano e autorizacao, sempre
# ``migrate aluno --database=erp``. Pre-migration o anti-reuso
# degrada para o cache compartilhado (Redis em staging/producao).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('aluno', '0014_sessoes_postgresql'),
    ]

    operations = [
        migrations.AddField(
            model_name='doisfatoresdono',
            name='ultimo_passo_totp',
            field=models.BigIntegerField(blank=True, null=True),
        ),
    ]
