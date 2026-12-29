from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("aluno", "0021_oauth_mercadopago")]
    operations = [
        migrations.CreateModel(
            name="AparelhoPush",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("academia_id", models.BigIntegerField(blank=True, null=True)),
                ("papel", models.CharField(max_length=20)),
                ("codigo", models.BigIntegerField()),
                ("plataforma", models.CharField(max_length=20)),
                ("token", models.TextField(unique=True)),
                ("ativo", models.BooleanField(default=True)),
                ("criado_em", models.DateTimeField(auto_now_add=True)),
                ("atualizado_em", models.DateTimeField(auto_now=True)),
                ("ultimo_uso_em", models.DateTimeField(blank=True, null=True)),
            ],
            options={"db_table": "plataforma_aparelho_push", "ordering": ["-atualizado_em"]},
        ),
        migrations.AddIndex(
            model_name="aparelhopush",
            index=models.Index(fields=["academia_id", "papel", "codigo", "ativo"], name="push_destinatario_idx"),
        ),
        migrations.AddConstraint(
            model_name="aparelhopush",
            constraint=models.CheckConstraint(condition=models.Q(papel__in=["aluno", "instrutor"]), name="push_papel_check"),
        ),
        migrations.AddConstraint(
            model_name="aparelhopush",
            constraint=models.CheckConstraint(condition=models.Q(plataforma__in=["android", "ios"]), name="push_plataforma_check"),
        ),
    ]
