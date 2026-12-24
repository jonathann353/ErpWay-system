"""Provas do comando zerar_banco_teste.

Simulacao nao apaga, confirmacao errada recusa, ambiente que nao e
de teste recusa, e aplicar zera contas/plataforma preservando
migrations, contenttypes e permissoes.
"""

from io import StringIO

from django.contrib.auth.models import Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings

from aluno.management.commands.zerar_banco_teste import FRASE_CONFIRMACAO
from aluno.models_plataforma import Academia


@override_settings(DEBUG=True)
class ZerarBancoTesteTests(TestCase):
    def setUp(self):
        User.objects.create_user("dono-teste", password="x")
        Academia.objects.create(
            nome="Academia Teste", slug="academia-teste",
            nome_responsavel="Responsavel",
            email_responsavel="resp@example.com")

    def _migrations(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM django_migrations")
            return cursor.fetchone()[0]

    def test_simulacao_conta_e_nao_apaga(self):
        saida = StringIO()
        call_command("zerar_banco_teste", database="default",
                     stdout=saida)
        texto = saida.getvalue()
        self.assertIn("Simulacao: nada foi apagado", texto)
        self.assertIn("auth_user: 1 registro(s)", texto)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Academia.objects.count(), 1)

    def test_confirmacao_errada_recusa_sem_apagar(self):
        with self.assertRaises(CommandError):
            call_command(
                "zerar_banco_teste", database="default", aplicar=True,
                backup_conferido=True, confirmo="zerar tudo",
                stdout=StringIO())
        self.assertEqual(User.objects.count(), 1)

    def test_sem_backup_conferido_recusa(self):
        with self.assertRaises(CommandError):
            call_command(
                "zerar_banco_teste", database="default", aplicar=True,
                confirmo=FRASE_CONFIRMACAO, stdout=StringIO())
        self.assertEqual(User.objects.count(), 1)

    @override_settings(DEBUG=False)
    def test_fora_de_ambiente_teste_recusa(self):
        with self.assertRaises(CommandError):
            call_command("zerar_banco_teste", database="default",
                         stdout=StringIO())
        self.assertEqual(User.objects.count(), 1)

    def test_aplicar_zera_e_preserva_migrations(self):
        migrations_antes = self._migrations()
        tipos_antes = ContentType.objects.count()
        permissoes_antes = Permission.objects.count()
        saida = StringIO()
        call_command(
            "zerar_banco_teste", database="default", aplicar=True,
            backup_conferido=True, confirmo=FRASE_CONFIRMACAO,
            stdout=saida)
        self.assertIn("Banco de teste zerado", saida.getvalue())
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Academia.objects.count(), 0)
        self.assertEqual(self._migrations(), migrations_antes)
        self.assertEqual(ContentType.objects.count(), tipos_antes)
        self.assertEqual(Permission.objects.count(), permissoes_antes)
