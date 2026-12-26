"""Testes de convite e primeiro acesso do responsavel.

Banco efemero e e-mail em memoria: nenhum teste toca banco real
nem envia e-mail de verdade. O token cru so aparece no corpo do
e-mail em memoria; tela do dono e auditoria nunca o expoem.
"""

import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aluno import views

from .dominios.contas import autenticacao

from .dominios.contas import convites
from aluno.dominios.core import base
from aluno.models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    ConviteAcademia,
    VinculoAcademia,
)
from aluno.tests import FakeSupabase
from aluno.tests_dono import CONFIG, DADOS, AreaDoDonoBase, sessao

EMAIL_TESTE = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="erp@exemplo.com")
SENHA_FORTE = "Senha-Forte-Academia-2026!"


def token_do_email(indice=-1):
    corpo = mail.outbox[indice].body
    return re.search(r"/convite/([^/\s]+)/", corpo).group(1)


@EMAIL_TESTE
class EnvioConviteTests(AreaDoDonoBase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.entrar_como_dono()

    def test_cadastrar_envia_email_com_link_uso_unico(self):
        academia = self.criar_academia()
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ["carla@exemplo.com"])
        token = token_do_email()
        convite = ConviteAcademia.objects.get(academia=academia)
        self.assertIsNotNone(convite.enviado_em)
        self.assertNotEqual(convite.token_hash, token)
        self.assertTrue(convite.esta_valido())
        self.assertTrue(
            AuditoriaPlataforma.objects.filter(
                acao="convite_enviado", academia=academia).exists())
        # Token cru nao aparece na tela do dono nem na auditoria.
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertNotContains(resposta, token)
        for registro in AuditoriaPlataforma.objects.all():
            self.assertNotIn(token, str(registro.detalhes))

    def test_sem_smtp_fica_pendente_com_motivo(self):
        with override_settings(
                EMAIL_BACKEND=(
                    "django.core.mail.backends.smtp.EmailBackend"),
                EMAIL_HOST="", DEFAULT_FROM_EMAIL=""):
            academia = self.criar_academia()
            resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(len(mail.outbox), 0)
        convite = ConviteAcademia.objects.get(academia=academia)
        self.assertIsNone(convite.enviado_em)
        falha = AuditoriaPlataforma.objects.get(
            acao="convite_envio_falhou", academia=academia)
        self.assertEqual(falha.detalhes["motivo"],
                         convites.MOTIVO_SMTP_NAO_CONFIGURADO)
        self.assertContains(resposta, "e-mail não configurado")

    def test_falha_smtp_nao_derruba_cadastro_e_fica_pendente(self):
        with patch.object(convites, "send_mail",
                          side_effect=OSError("recusado")):
            academia = self.criar_academia()
        convite = ConviteAcademia.objects.get(academia=academia)
        self.assertIsNone(convite.enviado_em)
        falha = AuditoriaPlataforma.objects.get(
            acao="convite_envio_falhou", academia=academia)
        self.assertEqual(falha.detalhes["motivo"],
                         convites.MOTIVO_FALHA_ENVIO)

    def test_sem_tabela_vinculo_nao_envia_link_morto(self):
        with patch.object(convites, "vinculo_disponivel",
                          return_value=False):
            academia = self.criar_academia()
        self.assertEqual(len(mail.outbox), 0)
        falha = AuditoriaPlataforma.objects.get(
            acao="convite_envio_falhou", academia=academia)
        self.assertEqual(falha.detalhes["motivo"],
                         convites.MOTIVO_MIGRATION_PENDENTE)

    def test_reenviar_invalida_link_anterior(self):
        academia = self.criar_academia()
        token_antigo = token_do_email()
        self.client.post(
            reverse("dono_academia_convite",
                    args=[academia.pk, "reenviar"]))
        token_novo = token_do_email()
        self.assertNotEqual(token_antigo, token_novo)
        anonimo = Client()
        resposta = anonimo.get(
            reverse("convite_aceitar", args=[token_antigo]))
        self.assertContains(resposta, "cancelado ou substituído")
        resposta = anonimo.get(
            reverse("convite_aceitar", args=[token_novo]))
        self.assertContains(resposta, "Aceitar convite e entrar")

    def test_trocar_email_envia_para_novo_responsavel(self):
        academia = self.criar_academia()
        token_antigo = token_do_email()
        self.editar(academia, {"email_responsavel": "nova@exemplo.com",
                               "nome_responsavel": "Nova Pessoa"})
        self.assertEqual(mail.outbox[-1].to, ["nova@exemplo.com"])
        anonimo = Client()
        resposta = anonimo.get(
            reverse("convite_aceitar", args=[token_antigo]))
        self.assertContains(resposta, "cancelado ou substituído")


@EMAIL_TESTE
class AceiteConviteTests(AreaDoDonoBase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.entrar_como_dono()
        self.academia = self.criar_academia()
        self.token = token_do_email()
        self.anonimo = Client()
        self.url = reverse("convite_aceitar", args=[self.token])

    def aceitar(self, username="carla.admin", senha=SENHA_FORTE,
                confirmacao=None):
        return self.anonimo.post(self.url, {
            "username": username, "password1": senha,
            "password2": confirmacao if confirmacao is not None else senha,
            "ciencia_privacidade": "on"})

    def test_aceite_cria_admin_vinculado_e_entra(self):
        resposta = self.anonimo.get(self.url)
        self.assertContains(resposta, "Academia Norte")
        self.assertContains(resposta, "administrador")
        resposta = self.aceitar()
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/dashboard/")
        usuario = get_user_model().objects.get(username="carla.admin")
        self.assertFalse(usuario.is_superuser)
        self.assertFalse(usuario.is_staff)
        self.assertTrue(usuario.is_active)
        self.assertEqual(usuario.email, "carla@exemplo.com")
        vinculo = VinculoAcademia.objects.get(usuario=usuario)
        self.assertEqual(vinculo.academia, self.academia)
        self.assertEqual(vinculo.papel, "admin")
        self.assertTrue(vinculo.ativo)
        convite = ConviteAcademia.objects.get(academia=self.academia)
        self.assertEqual(convite.status, ConviteAcademia.Status.ACEITO)
        self.assertEqual(convite.aceito_por, usuario)
        self.assertEqual(self.anonimo.session["papel"], "admin")
        self.assertEqual(self.anonimo.session["academia_id"],
                         self.academia.pk)
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="convite_aceito", academia=self.academia).exists())
        # Admin vinculado nao e dono da plataforma.
        self.assertEqual(
            self.anonimo.get(reverse("dono_dashboard")).status_code,
            403)

    def test_convite_usado_nao_aceita_de_novo(self):
        self.aceitar()
        outro = Client()
        resposta = outro.get(self.url)
        self.assertContains(resposta, "já foi utilizado")
        resposta = outro.post(self.url, {
            "username": "outra.pessoa", "password1": SENHA_FORTE,
            "password2": SENHA_FORTE,
            "ciencia_privacidade": "on"})
        self.assertContains(resposta, "já foi utilizado")
        self.assertFalse(get_user_model().objects.filter(
            username="outra.pessoa").exists())
        self.assertEqual(VinculoAcademia.objects.count(), 1)

    def test_token_invalido_expirado_e_cancelado(self):
        resposta = self.anonimo.get(
            reverse("convite_aceitar", args=["token-que-nao-existe"]))
        self.assertContains(resposta, "não é válido")

        convite = ConviteAcademia.objects.get(academia=self.academia)
        convite.expira_em = timezone.now() - timedelta(minutes=1)
        convite.save(update_fields=["expira_em"])
        resposta = self.anonimo.get(self.url)
        self.assertContains(resposta, "expirou")
        resposta = self.aceitar()
        self.assertContains(resposta, "expirou")
        self.assertFalse(get_user_model().objects.filter(
            username="carla.admin").exists())

        convite.expira_em = timezone.now() + timedelta(days=1)
        convite.status = ConviteAcademia.Status.REVOGADO
        convite.save(update_fields=["expira_em", "status"])
        resposta = self.anonimo.get(self.url)
        self.assertContains(resposta, "cancelado ou substituído")

    def test_academia_suspensa_e_cancelada_nao_aceita(self):
        for status, trecho in (
                (Academia.Status.SUSPENSA, "suspensa"),
                (Academia.Status.CANCELADA, "cancelado")):
            self.academia.status = status
            self.academia.save(update_fields=["status"])
            resposta = self.anonimo.get(self.url)
            self.assertContains(resposta, trecho)
            resposta = self.aceitar()
            self.assertContains(resposta, trecho)
        self.assertFalse(get_user_model().objects.filter(
            username="carla.admin").exists())
        convite = ConviteAcademia.objects.get(academia=self.academia)
        self.assertEqual(convite.status,
                         ConviteAcademia.Status.PENDENTE)

    def test_senha_fraca_divergente_e_username_reservado(self):
        resposta = self.aceitar(senha="12345678")
        self.assertContains(resposta, "senha")
        resposta = self.aceitar(confirmacao="Outra-Senha-Forte-2026!")
        self.assertContains(resposta, "não coincidem")
        resposta = self.aceitar(username="jonathan-dono")
        self.assertContains(resposta, "não está disponível")
        resposta = self.aceitar(username="com espaco")
        self.assertContains(resposta, "usuário válido")
        self.assertFalse(get_user_model().objects.filter(
            username="carla.admin").exists())
        convite = ConviteAcademia.objects.get(academia=self.academia)
        self.assertEqual(convite.status,
                         ConviteAcademia.Status.PENDENTE)

    def test_username_e_email_duplicados_sem_conta_parcial(self):
        get_user_model().objects.create_user(
            "carla.admin", email="outra@exemplo.com",
            password=SENHA_FORTE)
        resposta = self.aceitar()
        self.assertContains(resposta, "já existe")
        self.assertEqual(VinculoAcademia.objects.count(), 0)

        get_user_model().objects.create_user(
            "dona.do.email", email="carla@exemplo.com",
            password=SENHA_FORTE)
        resposta = self.aceitar(username="carla.nova")
        self.assertContains(resposta, "conta com este e-mail")
        self.assertFalse(get_user_model().objects.filter(
            username="carla.nova").exists())
        convite = ConviteAcademia.objects.get(academia=self.academia)
        self.assertEqual(convite.status,
                         ConviteAcademia.Status.PENDENTE)

    def test_rate_limit_do_aceite(self):
        for _ in range(10):
            self.aceitar(senha="12345678")
        resposta = self.aceitar()
        self.assertEqual(resposta.status_code, 429)
        self.assertFalse(get_user_model().objects.filter(
            username="carla.admin").exists())

    def test_login_posterior_do_admin_vinculado(self):
        self.aceitar()
        usuario = get_user_model().objects.get(username="carla.admin")
        linha = {
            "id": usuario.pk, "username": usuario.username,
            "password": usuario.password, "email": usuario.email,
            "is_active": True, "is_superuser": False,
            "is_staff": False}
        cliente = Client()
        with patch.object(base, "supabase",
                          FakeSupabase({"auth_user": [linha]})):
            resposta = cliente.post("/", {
                "username": "carla.admin", "password": SENHA_FORTE})
        self.assertEqual(resposta.status_code, 302)
        # Animacao pos-login antes da tela do papel.
        self.assertEqual(resposta.url, "/bem-vindo/")
        self.assertEqual(
            cliente.session["animacao_destino"], "/dashboard/")
        self.assertEqual(cliente.session["papel"], "admin")
        self.assertEqual(cliente.session["academia_id"],
                         self.academia.pk)

    def test_suspensa_bloqueia_login_e_operacao(self):
        self.aceitar()
        usuario = get_user_model().objects.get(username="carla.admin")
        # Operando: rota admin responde (redirect da busca).
        self.assertEqual(self.anonimo.get("/buscar/").status_code, 302)
        self.academia.status = Academia.Status.SUSPENSA
        self.academia.save(update_fields=["status"])
        resposta = self.anonimo.get("/buscar/")
        self.assertEqual(resposta.status_code, 403)
        self.assertContains(resposta, "suspensa", status_code=403)
        # Sair continua possivel.
        self.assertEqual(
            self.anonimo.post(reverse("logout")).status_code, 200)
        # Login novo tambem e recusado, mas com a mensagem
        # generica: motivo interno nao enumera no login.
        linha = {
            "id": usuario.pk, "username": usuario.username,
            "password": usuario.password, "email": usuario.email,
            "is_active": True, "is_superuser": False,
            "is_staff": False}
        cliente = Client()
        with patch.object(base, "supabase",
                          FakeSupabase({"auth_user": [linha]})):
            resposta = cliente.post("/", {
                "username": "carla.admin", "password": SENHA_FORTE})
        self.assertContains(resposta, "Usuário ou senha inválidos.")
        self.assertNotContains(resposta, "suspensa")
        self.assertNotIn("papel", cliente.session)

    def test_checklist_e_pendentes_refletem_aceite(self):
        self.aceitar()
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertContains(resposta, "Aceito")
        self.assertContains(resposta, "Nenhum convite pendente")


class LegadoERouterTests(AreaDoDonoBase):
    def setUp(self):
        cache.clear()

    def test_login_legado_superusuario_sem_vinculo(self):
        linha = {
            "id": self.admin_academia.pk,
            "username": self.admin_academia.username,
            "password": self.admin_academia.password,
            "email": "", "is_active": True,
            "is_superuser": True, "is_staff": True}
        with patch.object(base, "supabase",
                          FakeSupabase({"auth_user": [linha]})):
            resposta = self.client.post("/", {
                "username": "admin-academia",
                "password": "segredo-teste-1"})
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/bem-vindo/")
        self.assertEqual(
            self.client.session["animacao_destino"], "/dashboard/")
        self.assertEqual(self.client.session["papel"], "admin")
        self.assertNotIn("academia_id", self.client.session)

    def test_router_mantem_vinculo_fora_do_sqlite(self):
        from erpway.database_router import PlataformaRouter

        router = PlataformaRouter()
        self.assertFalse(router.allow_migrate(
            "default", "aluno", "vinculoacademia"))
        self.assertTrue(router.allow_migrate(
            "erp", "aluno", "vinculoacademia"))

    def test_preparar_migrations_pronto_0004(self):
        from aluno.management.commands.preparar_migrations_fase1 import (
            COLUNAS_0003, COLUNAS_INTERNAS_ATUAIS, MIGRATIONS_ATE_0003,
            TABELAS_BASE, TABELAS_INTERNAS, TABELAS_VIVAS, classificar)

        internas = {("auth", "0001_initial"),
                    ("contenttypes", "0001_initial")}
        registros = set(internas) | {
            ("aluno", nome) for nome in MIGRATIONS_ATE_0003}
        tabelas = (set(TABELAS_VIVAS) | set(TABELAS_INTERNAS)
                   | set(TABELAS_BASE) | {"django_migrations"})
        colunas = {}
        for (tabela, coluna), tamanho in \
                COLUNAS_INTERNAS_ATUAIS.items():
            colunas.setdefault(tabela, {})[coluna] = tamanho
        for tabela, nomes in COLUNAS_0003.items():
            colunas.setdefault(tabela, {}).update(
                {nome: None for nome in nomes})
        cenario, motivos = classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "pronto_0004", motivos)
