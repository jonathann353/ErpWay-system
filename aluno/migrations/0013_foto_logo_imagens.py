# Foto de perfil e logo da academia em tabela separada
# (plataforma_imagem): bytes otimizados fora das tabelas de
# dominio, nenhuma leitura de lista carrega bytea e nenhuma
# consulta existente quebra antes de aplicar. Sem a tabela,
# foto/logo nao aparecem e upload e recusado com aviso.
# Aplicar e passo separado: backup conferido, plano e
# autorizacao, sempre ``migrate aluno --database=erp``.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('aluno', '0012_conversao_aula_experimental'),
    ]

    operations = [
        migrations.CreateModel(
            name='ImagemArmazenada',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('logo_academia', 'Logo da academia'), ('foto_aluno', 'Foto do aluno'), ('foto_instrutor', 'Foto do instrutor'), ('foto_admin', 'Foto do admin/responsavel')], max_length=20)),
                ('cod_registro', models.PositiveIntegerField(blank=True, null=True)),
                ('dados', models.BinaryField()),
                ('mime', models.CharField(max_length=40)),
                ('largura', models.PositiveIntegerField()),
                ('altura', models.PositiveIntegerField()),
                ('tamanho_bytes', models.PositiveIntegerField()),
                ('hash_sha256', models.CharField(max_length=64)),
                ('criado_em', models.DateTimeField(auto_now_add=True)),
                ('atualizado_em', models.DateTimeField(auto_now=True)),
                ('academia', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='imagens', to='aluno.academia')),
            ],
            options={
                'db_table': 'plataforma_imagem',
                'ordering': ['academia_id', 'tipo', 'cod_registro'],
                'constraints': [models.UniqueConstraint(condition=models.Q(('tipo', 'logo_academia')), fields=('academia', 'tipo'), name='imagem_logo_unica_por_academia'), models.UniqueConstraint(condition=models.Q(('cod_registro__isnull', False)), fields=('academia', 'tipo', 'cod_registro'), name='imagem_foto_unica_por_registro')],
            },
        ),
    ]
