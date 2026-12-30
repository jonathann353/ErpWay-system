# Push com o app fechado tambem para o admin da academia.
#
# O app do admin registra o aparelho com papel 'admin' e
# codigo = id do usuario; a notificacao do admin segue
# destinatario unico (codigo None) e o envio procura os
# aparelhos de admin da academia. Antes desta migration o
# registro do admin e recusado pela constraint e o app mostra
# o estado sem fingir push; aluno/instrutor nao mudam.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("aluno", "0023_dia_vencimento_aluno")]
    operations = [
        migrations.RemoveConstraint(
            model_name="aparelhopush",
            name="push_papel_check",
        ),
        migrations.AddConstraint(
            model_name="aparelhopush",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    papel__in=["aluno", "instrutor", "admin"]),
                name="push_papel_check"),
        ),
    ]
