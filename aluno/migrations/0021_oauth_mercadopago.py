from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("aluno", "0020_modalidades_pagamento")]
    operations = [
        migrations.AddField(
            model_name="gatewayacademia", name="origem_conexao",
            field=models.CharField(
                choices=[("manual", "Chave colada"),
                         ("oauth", "Conexao autorizada")],
                default="manual", max_length=20)),
        migrations.AddField(
            model_name="gatewayacademia",
            name="oauth_refresh_token_cifrado",
            field=models.TextField(blank=True)),
        migrations.AddField(
            model_name="gatewayacademia", name="oauth_user_id",
            field=models.CharField(blank=True, max_length=80)),
        migrations.AddField(
            model_name="gatewayacademia", name="oauth_scope",
            field=models.CharField(blank=True, max_length=300)),
        migrations.AddField(
            model_name="gatewayacademia", name="oauth_status",
            field=models.CharField(blank=True, max_length=30)),
        migrations.AddField(
            model_name="gatewayacademia", name="oauth_conectado_em",
            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(
            model_name="assinaturaaluno", name="cartao_bandeira",
            field=models.CharField(blank=True, max_length=40)),
        migrations.AddField(
            model_name="assinaturaaluno", name="cartao_final",
            field=models.CharField(blank=True, max_length=4)),
        migrations.AlterField(
            model_name="gatewayacademia", name="gateway",
            field=models.CharField(
                choices=[("mercadopago", "Mercado Pago"),
                         ("asaas", "Asaas"), ("pagbank", "PagBank"),
                         ("pagarme", "Pagar.me"),
                         ("stripe", "Stripe"),
                         ("banco_direto", "Banco direto (Pix)")],
                default="mercadopago", max_length=30)),
        migrations.AddField(
            model_name="gatewayacademia", name="conta_externa_id",
            field=models.CharField(blank=True, max_length=120)),
        migrations.AddField(
            model_name="gatewayacademia", name="chave_pix",
            field=models.CharField(blank=True, max_length=140)),
        migrations.AddField(
            model_name="gatewayacademia", name="nome_recebedor",
            field=models.CharField(blank=True, max_length=80)),
        migrations.AddField(
            model_name="gatewayacademia", name="cidade_recebedor",
            field=models.CharField(blank=True, max_length=60)),
        migrations.AddField(
            model_name="gatewayacademia", name="oauth_expira_em",
            field=models.DateTimeField(blank=True, null=True)),
    ]
