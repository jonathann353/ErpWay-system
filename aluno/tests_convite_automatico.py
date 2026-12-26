"""Convite automatico ao cadastrar aluno/instrutor.

Cadastro salvo nunca depende do e-mail: sucesso envia, falha
SMTP/sem configuracao/sem e-mail/inativo fica pendente com
motivo na resposta, sem duplicar convite valido ja enviado.
"""

from unittest.mock import patch

from django.contrib.messages import get_messages
from django.core import mail
from django.test import override_settings
from django.urls import reverse

from aluno.dominios.academia import servicos as servicos_academia
from aluno.dominios.contas import convites
from aluno.dominios.contas import servicos as servicos_contas
from aluno.dominios.core import base
from aluno.dominios.core.servicos import ContextoOperacao
from aluno.models_espelho import AlunoEspelho, InstrutorEspelho, PlanoEspelho
from aluno.models_plataforma import ConvitePrimeiroAcesso
from aluno.tests_b02 import EMAIL_TESTE, DominioEspelhoBase


@EMAIL_TESTE
class ConviteAutomaticoTests(DominioEspelhoBase):
    def setUp(self):
        super().setUp()
        self.plano, _ = PlanoEspelho.objects.get_or_create(
            slug="mensal",
            defaults={"nome": "Mensal", "valor_mensal": 100,
                      "duracao_meses": 1})

    def tearDown(self):
        super().tearDown()
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM planos")

    def _mensagens(self, resposta):
        return [(m.level_tag, str(m))
                for m in get_messages(resposta.wsgi_request)]

    def _cadastrar_instrutor(self, email="novo.inst@exemplo.com"):
        def criar(dados, fallback):
            return InstrutorEspelho.objects.create(
                nome=dados["nome"], sobrenome=dados.get("sobrenome"),
                email=dados.get("email"), status=True).cod_instrutor

        with patch.object(base, "supabase", self.fake_dominio()), \
                patch.object(servicos_academia.escritas_orm,
                             "criar_instrutor", criar):
            return self.client.post(reverse("cadastrar_instrutor"), {
                "nome": "Novo", "sobrenome": "Instrutor",
                "email": email, "telefone": "51",
                "funcao": "Musculação"})

    def _cadastrar_aluno(self, status="Ativo",
                         email="novo.aluno@exemplo.com"):
        def criar(dados, fallback):
            return AlunoEspelho.objects.create(
                nome=dados["nome"], sobrenome=dados.get("sobrenome"),
                documento=dados.get("documento"),
                email=dados.get("email"),
                cod_instrutor_id=int(dados["Cod_instrutor"]),
                cod_plano_id=int(dados["Cod_plano"]),
                status="true" if dados["status"] else "false",
                ).cod_aluno

        fake = self.fake_dominio()
        fake.dados_por_tabela["planos"] = [{"id": self.plano.id}]
        with patch.object(base, "supabase", fake), \
                patch.object(servicos_academia.escritas_orm,
                             "criar_aluno", criar):
            return self.client.post(reverse("cadastrar_aluno"), {
                "nome": "Novo", "sobrenome": "Aluno", "cpf": "999",
                "email": email, "telefone": "51",
                "Cod_instrutor": str(self.instrutor.cod_instrutor),
                "status": status, "data_nascimento": "2000-01-01",
                "sexo": "Masculino", "plano": str(self.plano.id)})

    def test_cadastrar_instrutor_envia_convite_automatico(self):
        resposta = self._cadastrar_instrutor()
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["novo.inst@exemplo.com"])
        convite = ConvitePrimeiroAcesso.objects.get(papel="instrutor")
        self.assertIsNotNone(convite.enviado_em)
        mensagens = self._mensagens(resposta)
        self.assertTrue(any(
            nivel == "success" and "Convite de primeiro acesso enviado"
            in texto for nivel, texto in mensagens))
        estado = convites.estados_primeiro_acesso()[
            ("instrutor", convite.cod_registro)]
        self.assertEqual(estado["rotulo"], "Convite enviado")

    def test_cadastrar_aluno_envia_e_nao_duplica_valido(self):
        resposta = self._cadastrar_aluno()
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        convite = ConvitePrimeiroAcesso.objects.get(papel="aluno")
        contexto = ContextoOperacao(
            usuario_id=self.admin.pk, username=self.admin.username,
            base_url="http://testserver")
        with patch.object(base, "supabase", self.fake_dominio()):
            nivel, mensagem = servicos_contas.enviar_convite_automatico(
                contexto, "aluno", convite.cod_registro,
                email="novo.aluno@exemplo.com")
        self.assertEqual(nivel, "success")
        self.assertIn("já enviado", mensagem)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(ConvitePrimeiroAcesso.objects.count(), 1)

    def test_smtp_recusa_salva_e_avisa_pendente(self):
        with patch.object(convites, "send_mail",
                          side_effect=RuntimeError("recusou")):
            resposta = self._cadastrar_aluno()
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(AlunoEspelho.objects.filter(
            email="novo.aluno@exemplo.com").exists())
        convite = ConvitePrimeiroAcesso.objects.get(papel="aluno")
        self.assertIsNone(convite.enviado_em)
        mensagens = self._mensagens(resposta)
        self.assertTrue(any(
            nivel == "warning" and "Aluno cadastrado com sucesso" in texto
            and "servidor de e-mail recusou" in texto
            for nivel, texto in mensagens))
        estado = convites.estados_primeiro_acesso()[
            ("aluno", convite.cod_registro)]
        self.assertEqual(estado["rotulo"], "Convite pendente de envio")

    def test_sem_smtp_salva_e_avisa_pendente(self):
        with override_settings(
                EMAIL_BACKEND=(
                    "django.core.mail.backends.smtp.EmailBackend"),
                EMAIL_HOST="", DEFAULT_FROM_EMAIL=""):
            resposta = self._cadastrar_instrutor()
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(mail.outbox), 0)
        convite = ConvitePrimeiroAcesso.objects.get(papel="instrutor")
        self.assertIsNone(convite.enviado_em)
        mensagens = self._mensagens(resposta)
        self.assertTrue(any(
            nivel == "warning" and "e-mail não configurado" in texto
            for nivel, texto in mensagens))

    def test_trocar_usuario_sugerido_salva_o_escolhido(self):
        self._cadastrar_aluno()
        from aluno.tests_b02 import token_do_email, SENHA_FORTE
        from django.test import Client
        convite = ConvitePrimeiroAcesso.objects.get(papel="aluno")
        resposta = Client().get(reverse(
            "convite_primeiro_acesso_aceitar",
            args=[token_do_email()]))
        self.assertContains(resposta, "o usuário salvo será exatamente")
        self.assertContains(resposta, 'value="novo.aluno"')
        anonimo = Client()
        resposta = anonimo.post(reverse(
            "convite_primeiro_acesso_aceitar",
            args=[token_do_email()]), {
                "username": "usuario.escolhido",
                "password1": SENHA_FORTE, "password2": SENHA_FORTE,
                "ciencia_privacidade": "on"})
        self.assertEqual(resposta.status_code, 302)
        from django.contrib.auth import get_user_model
        self.assertTrue(get_user_model().objects.filter(
            username="usuario.escolhido").exists())
        self.assertFalse(get_user_model().objects.filter(
            username="novo.aluno").exists())
        self.assertEqual(anonimo.session["username"],
                         "usuario.escolhido")
        convite.refresh_from_db()
        self.assertEqual(convite.aceito_por.username,
                         "usuario.escolhido")

    def test_sem_email_e_inativo_ficam_pendentes_sem_convite(self):
        resposta = self._cadastrar_instrutor(email="")
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(ConvitePrimeiroAcesso.objects.count(), 0)
        self.assertTrue(any(
            nivel == "warning" and "Convite de primeiro acesso pendente"
            in texto for nivel, texto in self._mensagens(resposta)))

        resposta = self._cadastrar_aluno(status="Inativo")
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(ConvitePrimeiroAcesso.objects.count(), 0)
        self.assertTrue(any(
            nivel == "warning" and "inativo não recebe convite" in texto
            for nivel, texto in self._mensagens(resposta)))
