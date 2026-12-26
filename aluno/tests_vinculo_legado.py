"""Pos-backfill: contas legadas vinculadas sem reabrir o B02.

Reproduz o estado real de 2026-12-23: migrations aplicadas,
261 registros backfillados para a academia 1, admin legado sem
VinculoAcademia vendo tela vazia e aluno/instrutor ouvindo
"nao vinculado" ao trocar de conta com sessao anterior.
"""

from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, TransactionTestCase
from django.urls import reverse

from aluno.dominios.core import base
from aluno.dominios.core import leituras_orm
from aluno.models_espelho import AlunoEspelho, InstrutorEspelho, PlanoEspelho
from aluno.models_plataforma import (
    Academia, AuditoriaPlataforma, VinculoAcademia,
)
from aluno.tests_b01 import FakeSupabase

MODELOS = (InstrutorEspelho, PlanoEspelho, AlunoEspelho)
SENHA = "senha-teste-123"


class PosBackfillBase(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.schema_editor() as editor:
            for modelo in MODELOS:
                editor.create_model(modelo)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            for modelo in reversed(MODELOS):
                editor.delete_model(modelo)
        super().tearDownClass()

    def tearDown(self):
        with connection.cursor() as cursor:
            for tabela in ("aluno", "instrutor", "planos"):
                cursor.execute(f"DELETE FROM {tabela}")
        leituras_orm._coluna_tenant_cache.clear()
        super().tearDown()

    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.academia = Academia.objects.create(
            nome="AtleticFit", slug="atleticfit",
            email_responsavel="a@exemplo.com",
            status=Academia.Status.ATIVA)
        self.outra = Academia.objects.create(
            nome="Outra", slug="outra",
            email_responsavel="b@exemplo.com",
            status=Academia.Status.ATIVA)
        self.admin_legado = User.objects.create_superuser(
            "admin-legado", password=SENHA)
        self.conta_aluno = User.objects.create_user(
            "aluno-legado", password=SENHA, email="outro@exemplo.com")
        self.conta_instrutor = User.objects.create_user(
            "instrutor-legado", password=SENHA)
        self.conta_duplicada = User.objects.create_user(
            "duplicado", password=SENHA)
        plano = PlanoEspelho.objects.create(
            slug="mensal", nome="Mensal", duracao_meses=1,
            valor_mensal=100, academia_id=self.academia.pk)
        self.instrutor = InstrutorEspelho.objects.create(
            nome="Igor", num_confef="1", telefone="51",
            funcao="Musculação", email="igor@exemplo.com",
            status=True, academia_id=self.academia.pk,
            id_auth_id=self.conta_instrutor.pk)
        self.aluno = AlunoEspelho.objects.create(
            nome="Maria", documento="doc1", email="maria@exemplo.com",
            telefone="51", cod_instrutor_id=self.instrutor.cod_instrutor,
            cod_plano_id=plano.pk, status="true",
            academia_id=self.academia.pk,
            id_auth=self.conta_aluno.pk)
        self.aluno_outra = AlunoEspelho.objects.create(
            nome="Beatriz", documento="doc2", email="bia@exemplo.com",
            telefone="51", cod_instrutor_id=self.instrutor.cod_instrutor,
            status="true", academia_id=self.outra.pk)
        for nome in ("DupUm", "DupDois"):
            AlunoEspelho.objects.create(
                nome=nome, documento=nome, email=f"{nome}@exemplo.com",
                telefone="51",
                cod_instrutor_id=self.instrutor.cod_instrutor,
                status="true", academia_id=self.academia.pk,
                id_auth=self.conta_duplicada.pk)

    def linhas_fake(self):
        return FakeSupabase({
            "aluno": [
                {"cod_aluno": self.aluno.cod_aluno, "nome": "MariaTeste",
                 "email": "maria@exemplo.com", "status": "true",
                 "Cod_instrutor": self.instrutor.cod_instrutor,
                 "academia_id": self.academia.pk},
                {"cod_aluno": self.aluno_outra.cod_aluno,
                 "nome": "BeatrizTeste", "email": "bia@exemplo.com",
                 "status": "true",
                 "Cod_instrutor": self.instrutor.cod_instrutor,
                 "academia_id": self.outra.pk},
            ],
            "instrutor": [{
                "cod_instrutor": self.instrutor.cod_instrutor,
                "nome": "Igor", "email": "igor@exemplo.com",
                "status": True, "academia_id": self.academia.pk}],
            "planos": [], "pagamentos": [],
            "avaliacao_fisica": [], "aulas_experimentais": [],
            "notificacoes": [], "treino": [], "exercicio": [],
        })

    def sessao_anterior(self, client, academia_id):
        session = client.session
        session["user_id"] = self.admin_legado.pk
        session["username"] = self.admin_legado.username
        session["papel"] = "admin"
        if academia_id is not None:
            session["academia_id"] = academia_id
        session.save()
        from django.conf import settings
        client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

    def login_orm(self, username, academia_anterior):
        """Login real com leitura ORM no banco de teste."""
        client = Client()
        self.sessao_anterior(client, academia_anterior)
        with patch.object(leituras_orm, "ALIAS_ERP", "default"), \
                patch.object(leituras_orm, "orm_configurado",
                             return_value=True), \
                patch("aluno.dominios.core.leituras_orm.base."
                      "orm_configurado", return_value=True), \
                patch("aluno.dominios.core.leituras_orm.base."
                      "ALIAS_ERP", "default"), \
                patch("aluno.dominios.core.leituras_orm.contas."
                      "ALIAS_ERP", "default"):
            leituras_orm._coluna_tenant_cache.clear()
            return client, client.post(reverse("login"), {
                "username": username, "password": SENHA})


class LoginPosBackfillTests(PosBackfillBase):
    def test_aluno_entra_trocando_de_conta_legada(self):
        client, resposta = self.login_orm("aluno-legado", None)
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/bem-vindo/")
        self.assertEqual(
            client.session["animacao_destino"],
            f"/perfil/{self.aluno.cod_aluno}/")
        self.assertEqual(client.session["academia_id"],
                         self.academia.pk)

    def test_instrutor_entra_com_sessao_de_outra_academia(self):
        client, resposta = self.login_orm(
            "instrutor-legado", self.outra.pk)
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/bem-vindo/")
        self.assertEqual(
            client.session["animacao_destino"],
            f"/dashboard_instrutor/{self.instrutor.cod_instrutor}/")
        self.assertEqual(client.session["academia_id"],
                         self.academia.pk)

    def test_id_auth_duplicado_e_recusado(self):
        client, resposta = self.login_orm("duplicado", None)
        # Mensagem generica, sem revelar duplicidade/vinculo.
        self.assertContains(resposta, "Usuário ou senha inválidos.")
        self.assertNotContains(resposta, "mais de um")
        self.assertNotIn("papel", client.session)


class ComandoVincularLegadoTests(PosBackfillBase):
    def rodar(self, *args):
        saida = StringIO()
        call_command("vincular_contas_legadas", *args, stdout=saida)
        return saida.getvalue()

    def test_dry_run_nao_grava_e_recusa_duplicado(self):
        texto = self.rodar(
            "--academia-id", str(self.academia.pk),
            "--admin-username", "admin-legado")
        self.assertIn("Dry-run", texto)
        self.assertIn("duplicado, recusado: 2", texto)
        self.assertIn("reconhecidos: 2", texto)
        self.assertEqual(VinculoAcademia.objects.count(), 0)
        self.assertEqual(AuditoriaPlataforma.objects.count(), 0)

    def test_aplicar_vincula_audita_e_e_idempotente(self):
        self.rodar("--academia-id", str(self.academia.pk),
                   "--admin-username", "admin-legado", "--aplicar")
        vinculo = VinculoAcademia.objects.get(
            usuario=self.admin_legado, papel="admin")
        self.assertTrue(vinculo.ativo)
        self.assertEqual(vinculo.academia_id, self.academia.pk)
        self.assertEqual(AuditoriaPlataforma.objects.filter(
            acao="vinculo_legado_admin").count(), 1)
        texto = self.rodar(
            "--academia-id", str(self.academia.pk),
            "--admin-username", "admin-legado", "--aplicar")
        self.assertIn("ja e admin ativo", texto)
        self.assertEqual(VinculoAcademia.objects.count(), 1)
        self.assertEqual(AuditoriaPlataforma.objects.filter(
            acao="vinculo_legado_admin").count(), 1)

    def test_admin_de_outra_academia_e_recusado(self):
        VinculoAcademia.objects.create(
            academia=self.outra, usuario=self.admin_legado,
            papel="admin", ativo=True)
        with self.assertRaises(CommandError):
            self.rodar("--academia-id", str(self.academia.pk),
                       "--admin-username", "admin-legado",
                       "--aplicar")
        self.assertFalse(VinculoAcademia.objects.filter(
            academia=self.academia).exists())

    def test_conta_que_e_registro_exige_confirmacao(self):
        with self.assertRaises(CommandError):
            self.rodar("--academia-id", str(self.academia.pk),
                       "--admin-username", "aluno-legado",
                       "--aplicar")

    def test_admin_vinculado_ve_so_a_academia(self):
        self.rodar("--academia-id", str(self.academia.pk),
                   "--admin-username", "admin-legado", "--aplicar")
        client = Client()
        session = client.session
        session["user_id"] = self.admin_legado.pk
        session["username"] = self.admin_legado.username
        session["papel"] = "admin"
        session["academia_id"] = self.academia.pk
        session.save()
        from django.conf import settings
        client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
        with patch.object(base, "supabase", self.linhas_fake()):
            resposta = client.get(reverse("dashboard"))
        self.assertContains(resposta, "MariaTeste")
        self.assertNotContains(resposta, "BeatrizTeste")

    def test_admin_sem_vinculo_nao_ve_academia(self):
        client = Client()
        session = client.session
        session["user_id"] = self.admin_legado.pk
        session["username"] = self.admin_legado.username
        session["papel"] = "admin"
        session.save()
        from django.conf import settings
        client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
        with patch.object(base, "supabase", self.linhas_fake()):
            resposta = client.get(reverse("dashboard"))
        self.assertNotContains(resposta, "MariaTeste")
        self.assertNotContains(resposta, "BeatrizTeste")
