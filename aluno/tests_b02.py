"""Testes do B02: cadastro publico fechado e convite aluno/instrutor.

Banco efemero com tabelas de dominio espelho criadas so para a
classe, e-mail em memoria e Supabase falso: nenhum teste toca
banco real nem envia e-mail de verdade.
"""

import re
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aluno import views

from .dominios.contas import convites
from aluno.dominios.core import base
from aluno.models_espelho import (
    AlunoEspelho,
    InstrutorEspelho,
    PlanoEspelho,
)
from aluno.models_plataforma import (
    AuditoriaPlataforma,
    ConvitePrimeiroAcesso,
)
from aluno.tests import FakeSupabase

EMAIL_TESTE = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="erp@exemplo.com",
    PLATFORM_OWNER_USERNAMES=("jonathan-dono",))
SENHA_FORTE = "Senha-Forte-Academia-2026!"


def token_do_email(indice=-1):
    corpo = mail.outbox[indice].body
    return re.search(
        r"/convite/primeiro-acesso/([^/\s]+)/", corpo).group(1)


class DominioEspelhoBase(TransactionTestCase):
    """Cria aluno/instrutor/planos no SQLite efemero da classe."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.schema_editor() as editor:
            editor.create_model(InstrutorEspelho)
            editor.create_model(PlanoEspelho)
            editor.create_model(AlunoEspelho)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            editor.delete_model(AlunoEspelho)
            editor.delete_model(PlanoEspelho)
            editor.delete_model(InstrutorEspelho)
        super().tearDownClass()

    def tearDown(self):
        # Delete cru: o delete do ORM tentaria cascata para
        # treino/avaliacao/pagamento, tabelas fora desta classe.
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM aluno")
            cursor.execute("DELETE FROM instrutor")
        super().tearDown()

    def setUp(self):
        cache.clear()
        mail.outbox = []
        User = get_user_model()
        self.admin = User.objects.create_user(
            "admin-academia", password="x", is_superuser=True,
            is_staff=True)
        self.instrutor = InstrutorEspelho.objects.create(
            nome="Igor Instrutor", num_confef="123", telefone="51",
            funcao="Musculação", email="igor@exemplo.com",
            status=True)
        self.aluno = AlunoEspelho.objects.create(
            nome="Maria", sobrenome="Silva", documento="123",
            email="maria@exemplo.com", telefone="51",
            cod_instrutor_id=self.instrutor.cod_instrutor,
            status="true")
        self.outro_aluno = AlunoEspelho.objects.create(
            nome="João", sobrenome="Souza", documento="456",
            email="joao@exemplo.com", telefone="51",
            cod_instrutor_id=self.instrutor.cod_instrutor,
            status="true")
        self.entrar_admin()

    def entrar_admin(self):
        session = self.client.session
        session["user_id"] = self.admin.pk
        session["username"] = self.admin.username
        session["papel"] = "admin"
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)

    def fake_dominio(self):
        return FakeSupabase({
            "aluno": [
                {"cod_aluno": self.aluno.cod_aluno, "nome": "Maria",
                 "sobrenome": "Silva",
                 "email": "maria@exemplo.com", "status": "true",
                 "ID_auth": None},
                {"cod_aluno": self.outro_aluno.cod_aluno,
                 "nome": "João", "sobrenome": "Souza",
                 "email": "joao@exemplo.com", "status": "true",
                 "ID_auth": None},
            ],
            "instrutor": [
                {"cod_instrutor": self.instrutor.cod_instrutor,
                 "nome": "Igor Instrutor",
                 "email": "igor@exemplo.com", "status": True,
                 "ID_auth": None},
            ],
        })

    def emitir(self, papel="aluno", codigo=None, email=None):
        codigo = codigo or (
            self.aluno.cod_aluno if papel == "aluno"
            else self.instrutor.cod_instrutor)
        dados = {"email": email} if email else {}
        with patch.object(base, "supabase", self.fake_dominio()):
            return self.client.post(
                reverse("enviar_convite_primeiro_acesso",
                        args=[papel, codigo]), dados)

    def aceitar(self, token, username="maria.aluna",
                senha=SENHA_FORTE, client=None):
        client = client or Client()
        return client.post(
            reverse("convite_primeiro_acesso_aceitar", args=[token]),
            {"username": username, "password1": senha,
             "password2": senha,
             "ciencia_privacidade": "on"}), client


@EMAIL_TESTE
class CadastroPublicoFechadoTests(DominioEspelhoBase):
    def test_register_nao_cria_conta_nem_orfa(self):
        anonimo = Client()
        resposta = anonimo.post(reverse("register"), {
            "username": "atacante", "email": "maria@exemplo.com",
            "password1": SENHA_FORTE, "password2": SENHA_FORTE,
            "ciencia_privacidade": "on"})
        self.assertEqual(resposta.status_code, 410)
        self.assertContains(resposta, "Acesso por convite",
                            status_code=410)
        self.assertFalse(get_user_model().objects.filter(
            username="atacante").exists())
        self.assertFalse(get_user_model().objects.filter(
            email="maria@exemplo.com").exists())

    def test_login_aponta_para_convite_sem_criar_conta(self):
        resposta = Client().get(reverse("login"))
        self.assertContains(resposta, "Acesso por convite")
        self.assertNotContains(resposta, "Criar conta")


@EMAIL_TESTE
class ConviteAlunoInstrutorTests(DominioEspelhoBase):
    def test_emitir_envia_email_so_com_hash_no_banco(self):
        resposta = self.emitir()
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["maria@exemplo.com"])
        token = token_do_email()
        convite = ConvitePrimeiroAcesso.objects.get(
            papel="aluno", cod_registro=self.aluno.cod_aluno)
        self.assertNotEqual(convite.token_hash, token)
        self.assertEqual(len(convite.token_hash), 64)
        self.assertIsNotNone(convite.enviado_em)
        self.assertTrue(convite.esta_valido())
        for registro in AuditoriaPlataforma.objects.all():
            self.assertNotIn(token, str(registro.detalhes))

    def test_aceite_aluno_vincula_so_o_registro_certo(self):
        self.emitir()
        token = token_do_email()
        resposta, anonimo = self.aceitar(token)
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(
            resposta.url, f"/perfil/{self.aluno.cod_aluno}/")
        usuario = get_user_model().objects.get(username="maria.aluna")
        self.assertFalse(usuario.is_superuser)
        self.assertFalse(usuario.is_staff)
        self.aluno.refresh_from_db()
        self.outro_aluno.refresh_from_db()
        self.assertEqual(self.aluno.id_auth, usuario.pk)
        self.assertIsNone(self.outro_aluno.id_auth)
        convite = ConvitePrimeiroAcesso.objects.get()
        self.assertEqual(convite.status,
                         ConvitePrimeiroAcesso.Status.ACEITO)
        self.assertEqual(anonimo.session["papel"], "aluno")
        self.assertEqual(anonimo.session["cod_aluno"],
                         self.aluno.cod_aluno)
        # Convidado nao e dono nem admin.
        self.assertEqual(
            anonimo.get(reverse("dono_dashboard")).status_code, 403)
        self.assertEqual(
            anonimo.get(reverse("dashboard")).status_code, 403)
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="convite_primeiro_acesso_aceito").exists())

    def test_aceite_instrutor_entra_na_area_dele(self):
        self.emitir(papel="instrutor")
        token = token_do_email()
        resposta, anonimo = self.aceitar(
            token, username="igor.instrutor")
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(
            resposta.url,
            f"/dashboard_instrutor/{self.instrutor.cod_instrutor}/")
        usuario = get_user_model().objects.get(
            username="igor.instrutor")
        self.instrutor.refresh_from_db()
        self.assertEqual(self.instrutor.id_auth_id, usuario.pk)
        self.assertEqual(anonimo.session["papel"], "instrutor")
        self.assertEqual(
            anonimo.get(reverse("dono_dashboard")).status_code, 403)
        self.assertEqual(
            anonimo.get(reverse("dashboard")).status_code, 403)

    def test_conta_existente_com_email_nunca_e_vinculada(self):
        # O ataque do B02: conta registrada antes com o e-mail da
        # pessoa. Nem cadastro nem convite vinculam essa conta.
        atacante = get_user_model().objects.create_user(
            "atacante", email="maria@exemplo.com", password="x")
        self.emitir()
        token = token_do_email()
        resposta, _anonimo = self.aceitar(token)
        self.assertContains(resposta, "Já existe uma conta")
        self.aluno.refresh_from_db()
        self.assertIsNone(self.aluno.id_auth)
        self.assertNotEqual(self.aluno.id_auth, atacante.pk)
        convite = ConvitePrimeiroAcesso.objects.get()
        self.assertEqual(convite.status,
                         ConvitePrimeiroAcesso.Status.PENDENTE)

    def test_token_usado_expirado_e_reenvio(self):
        self.emitir()
        token_antigo = token_do_email()
        self.emitir()
        token_novo = token_do_email()
        self.assertNotEqual(token_antigo, token_novo)
        resposta = Client().get(reverse(
            "convite_primeiro_acesso_aceitar", args=[token_antigo]))
        self.assertContains(resposta, "cancelado ou substituído")
        resposta, _anonimo = self.aceitar(token_novo)
        self.assertEqual(resposta.status_code, 302)
        total = get_user_model().objects.count()
        resposta, _outro = self.aceitar(
            token_novo, username="segunda.conta")
        self.assertContains(resposta, "já foi utilizado")
        self.assertEqual(get_user_model().objects.count(), total)

        convite, token = ConvitePrimeiroAcesso.emitir(
            "aluno", self.outro_aluno.cod_aluno, "João Souza",
            "joao@exemplo.com")
        convite.expira_em = timezone.now() - timedelta(minutes=1)
        convite.save(update_fields=["expira_em"])
        resposta = Client().get(reverse(
            "convite_primeiro_acesso_aceitar", args=[token]))
        self.assertContains(resposta, "expirou")

    def test_sem_smtp_fica_pendente_honesto(self):
        with override_settings(
                EMAIL_BACKEND=(
                    "django.core.mail.backends.smtp.EmailBackend"),
                EMAIL_HOST="", DEFAULT_FROM_EMAIL=""):
            resposta = self.emitir()
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(mail.outbox), 0)
        convite = ConvitePrimeiroAcesso.objects.get()
        self.assertIsNone(convite.enviado_em)
        falha = AuditoriaPlataforma.objects.get(
            acao="convite_primeiro_acesso_envio_falhou")
        self.assertEqual(
            falha.detalhes["motivo"],
            convites.MOTIVO_SMTP_NAO_CONFIGURADO)

    def test_sem_migration_0005_nao_emite_e_reabre_modal(self):
        with patch.object(convites, "primeiro_acesso_disponivel",
                          return_value=False):
            resposta = self.emitir(email="maria@exemplo.com")
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(ConvitePrimeiroAcesso.objects.count(), 0)
        erro = self.client.session["convite_primeiro_acesso_erro"]
        self.assertEqual(erro["email"], "maria@exemplo.com")
        self.assertIn("migration 0005", erro["mensagem"])

    def test_email_invalido_reabre_com_digitado_preservado(self):
        resposta = self.emitir(email="nao-e-email")
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(ConvitePrimeiroAcesso.objects.count(), 0)
        erro = self.client.session["convite_primeiro_acesso_erro"]
        self.assertEqual(erro["email"], "nao-e-email")
        self.assertIn("e-mail válido", erro["mensagem"])

    def test_ja_vinculado_e_inativo_nao_recebem_convite(self):
        self.aluno.id_auth = self.admin.pk
        self.aluno.save(update_fields=["id_auth"])
        fake = self.fake_dominio()
        fake.dados_por_tabela["aluno"][0]["ID_auth"] = self.admin.pk
        with patch.object(base, "supabase", fake):
            self.client.post(
                reverse("enviar_convite_primeiro_acesso",
                        args=["aluno", self.aluno.cod_aluno]), {})
        erro = self.client.session["convite_primeiro_acesso_erro"]
        self.assertIn("já tem login", erro["mensagem"])

        fake = self.fake_dominio()
        fake.dados_por_tabela["instrutor"][0]["status"] = False
        with patch.object(base, "supabase", fake):
            self.client.post(
                reverse("enviar_convite_primeiro_acesso",
                        args=["instrutor",
                              self.instrutor.cod_instrutor]), {})
        erro = self.client.session["convite_primeiro_acesso_erro"]
        self.assertIn("inativo", erro["mensagem"])
        self.assertEqual(ConvitePrimeiroAcesso.objects.count(), 0)

    def test_nao_admin_nao_emite(self):
        session = self.client.session
        session["papel"] = "instrutor"
        session["cod_instrutor"] = self.instrutor.cod_instrutor
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)
        resposta = self.emitir()
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(ConvitePrimeiroAcesso.objects.count(), 0)

    def test_username_do_dono_nao_nasce_pelo_convite(self):
        self.emitir()
        token = token_do_email()
        resposta, _anonimo = self.aceitar(
            token, username="jonathan-dono")
        self.assertContains(resposta, "não está disponível")
        self.assertFalse(get_user_model().objects.filter(
            username="jonathan-dono").exists())
        self.aluno.refresh_from_db()
        self.assertIsNone(self.aluno.id_auth)

    def test_trocar_email_revoga_antigo_e_reemite_para_o_novo(self):
        self.emitir()
        token = token_do_email()
        fake = self.fake_dominio()
        with patch.object(base, "supabase", fake):
            resposta = self.client.post(
                reverse("editar_aluno", args=[self.aluno.cod_aluno]),
                {"nome": "Maria", "sobrenome": "Silva",
                 "email": "maria.nova@exemplo.com"})
        self.assertEqual(resposta.status_code, 302)
        convites_registro = list(
            ConvitePrimeiroAcesso.objects.order_by("criado_em"))
        self.assertEqual(len(convites_registro), 2)
        self.assertEqual(convites_registro[0].status,
                         ConvitePrimeiroAcesso.Status.REVOGADO)
        self.assertEqual(convites_registro[1].status,
                         ConvitePrimeiroAcesso.Status.PENDENTE)
        self.assertEqual(convites_registro[1].email,
                         "maria.nova@exemplo.com")
        self.assertIsNotNone(convites_registro[1].enviado_em)
        self.assertEqual(mail.outbox[-1].to,
                         ["maria.nova@exemplo.com"])
        resposta = Client().get(reverse(
            "convite_primeiro_acesso_aceitar", args=[token]))
        self.assertContains(resposta, "cancelado ou substituído")

    def test_router_mantem_convite_fora_do_sqlite(self):
        from erpway.database_router import PlataformaRouter

        router = PlataformaRouter()
        self.assertFalse(router.allow_migrate(
            "default", "aluno", "conviteprimeiroacesso"))
        self.assertTrue(router.allow_migrate(
            "erp", "aluno", "conviteprimeiroacesso"))

    def test_preparar_migrations_pronto_0005(self):
        from aluno.management.commands.preparar_migrations_fase1 import (
            COLUNAS_0003, COLUNAS_INTERNAS_ATUAIS,
            MIGRATIONS_ATE_0004, TABELAS_ATE_0004, TABELAS_INTERNAS,
            TABELAS_VIVAS, classificar)

        internas = {("auth", "0001_initial"),
                    ("contenttypes", "0001_initial")}
        registros = set(internas) | {
            ("aluno", nome) for nome in MIGRATIONS_ATE_0004}
        tabelas = (set(TABELAS_VIVAS) | set(TABELAS_INTERNAS)
                   | set(TABELAS_ATE_0004) | {"django_migrations"})
        colunas = {}
        for (tabela, coluna), tamanho in \
                COLUNAS_INTERNAS_ATUAIS.items():
            colunas.setdefault(tabela, {})[coluna] = tamanho
        for tabela, nomes in COLUNAS_0003.items():
            colunas.setdefault(tabela, {}).update(
                {nome: None for nome in nomes})
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "pronto_0005", motivos)

    def test_diagnostico_legados_so_conta(self):
        from aluno.management.commands.diagnostico_vinculos_legados \
            import coletar

        get_user_model().objects.create_user(
            "orfa", email="orfa@exemplo.com", password="x")
        resultado = coletar("default")
        self.assertEqual(resultado["contas_ativas_sem_vinculo"], 1)
        self.assertEqual(resultado["alunos_ativos_sem_login"], 2)
        self.assertEqual(
            resultado["instrutores_ativos_sem_login"], 1)
        self.assertEqual(resultado["id_auth_sem_conta"], 0)
        self.assertNotIn("orfa@exemplo.com", str(resultado))
