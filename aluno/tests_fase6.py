"""Testes da Fase 6: producao e LGPD operacional.

Mocks/SQLite efemero: nenhum teste toca banco real, envia
e-mail, gera Pix ou faz deploy. Cobre rotas publicas, ciencia
registrada/recusada, exportacao so propria/do tenant, exclusao
solicitada/aprovada anonimizando e preservando o financeiro,
healthz, cabecalhos/estaticos e retencao em dry-run.
"""

import json
import logging
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from erpway.log_format import FormatadorJson, mascarar

from .dominios.academia import onboarding
from .dominios.contas import servicos_convite
from .dominios.core import lgpd
from .models_espelho import (
    AlunoEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
)
from .models_plataforma import (
    AuditoriaPlataforma,
    ConsentimentoTitular,
    ConvitePrimeiroAcesso,
    SolicitacaoTitular,
)
from .tests_b01 import DuasAcademiasBase

SENHA_FORTE = "Senha-Forte-Academia-2026!"


class Fase6Base(DuasAcademiasBase):
    def entrar_titular(self, papel="aluno", rotulo="a"):
        dados = self.dados[rotulo]
        registro = dados[papel]
        usuario = get_user_model().objects.create_user(
            f"{papel}-{rotulo}-lgpd", password="x")
        if papel == "aluno":
            AlunoEspelho.objects.filter(
                cod_aluno=registro.cod_aluno).update(
                    id_auth=usuario.pk)
        else:
            from .models_espelho import InstrutorEspelho
            InstrutorEspelho.objects.filter(
                cod_instrutor=registro.cod_instrutor).update(
                    id_auth_id=usuario.pk)
        client = Client()
        session = client.session
        session["user_id"] = usuario.pk
        session["username"] = usuario.username
        session["papel"] = papel
        session["academia_id"] = dados["academia"].pk
        session["academia_nome"] = dados["academia"].nome
        if papel == "aluno":
            session["cod_aluno"] = registro.cod_aluno
        else:
            session["cod_instrutor"] = registro.cod_instrutor
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)
        return client, usuario


class RotasPublicasTests(Fase6Base):
    def test_privacidade_e_termos_publicos_sem_marca_herdada(self):
        anonimo = Client()
        for nome in ("privacidade", "termos"):
            resposta = anonimo.get(reverse(nome))
            self.assertEqual(resposta.status_code, 200)
            conteudo = resposta.content.decode()
            self.assertIn("ERP Way", conteudo)
            self.assertNotIn("Atletic", conteudo)
            self.assertNotIn("sendpulse", conteudo.lower())
            self.assertIn("revisão jurídica", conteudo)
        privacidade = anonimo.get(
            reverse("privacidade")).content.decode()
        self.assertIn("controladora", privacidade)
        self.assertIn("operador", privacidade)
        self.assertIn("Meus dados", privacidade)

    @override_settings(
        ERP_PRIVACIDADE_CONTATO_EMAIL="privacidade@exemplo.com")
    def test_contato_configuravel_por_ambiente(self):
        resposta = Client().get(reverse("privacidade"))
        self.assertContains(resposta, "privacidade@exemplo.com")

    def test_login_e_rodape_linkam_textos(self):
        resposta = Client().get(reverse("login"))
        self.assertContains(resposta, reverse("privacidade"))
        self.assertContains(resposta, reverse("termos"))

    def test_healthz_leve_sem_dado_sensivel(self):
        resposta = Client().get(reverse("healthz"))
        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(dados["status"], "ok")
        self.assertEqual(dados["app"], "ok")
        self.assertIn(dados["banco"],
                      ("ok", "nao_configurado"))
        self.assertEqual(
            resposta.headers.get("Cache-Control"),
            "max-age=0, no-cache, no-store, must-revalidate, private")

    def test_cabecalhos_de_seguranca(self):
        resposta = Client().get(reverse("privacidade"))
        self.assertEqual(
            resposta.headers.get("X-Content-Type-Options"),
            "nosniff")
        self.assertEqual(
            resposta.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("camera=()",
                      resposta.headers.get("Permissions-Policy", ""))
        self.assertEqual(
            resposta.headers.get(
                "Cross-Origin-Opener-Policy"), "same-origin")

    def test_404_na_identidade_sem_detalhe(self):
        client, _ = self.entrar_titular()
        resposta = client.get("/rota-que-nao-existe/")
        self.assertEqual(resposta.status_code, 404)
        self.assertContains(resposta, "404", status_code=404)
        self.assertNotContains(
            resposta, "Traceback", status_code=404)

    def test_estatico_whitenoise_configurado(self):
        self.assertIn(
            "whitenoise.middleware.WhiteNoiseMiddleware",
            settings.MIDDLEWARE)
        self.assertEqual(
            settings.STORAGES["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedStaticFilesStorage")


class ConsentimentoTests(Fase6Base):
    def _convite(self):
        aluno = self.dados["a"]["aluno"]
        token = "token-fase6-teste"
        import hashlib
        ConvitePrimeiroAcesso.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=aluno.cod_aluno, nome="MariaA Silva",
            email=aluno.email,
            token_hash=hashlib.sha256(
                token.encode()).hexdigest(),
            expira_em=timezone.now() + timedelta(days=7))
        return token

    def test_aceite_sem_ciencia_recusa_sem_criar_conta(self):
        token = self._convite()
        resultado = servicos_convite.aceitar_convite_primeiro_acesso(
            token,
            {"username": "maria.lgpd", "password1": SENHA_FORTE,
             "password2": SENHA_FORTE},
            "127.0.0.1")
        contexto = resultado.dados["contexto"]
        self.assertIn(lgpd.MENSAGEM_CIENCIA, contexto["erros"])
        self.assertFalse(get_user_model().objects.filter(
            username="maria.lgpd").exists())
        self.assertEqual(ConsentimentoTitular.objects.count(), 0)

    def test_aceite_com_ciencia_registra_versao_e_ator(self):
        token = self._convite()
        resultado = servicos_convite.aceitar_convite_primeiro_acesso(
            token,
            {"username": "maria.lgpd", "password1": SENHA_FORTE,
             "password2": SENHA_FORTE,
             "ciencia_privacidade": "on"},
            "127.0.0.1")
        self.assertIn("sessao", resultado.dados)
        consentimento = ConsentimentoTitular.objects.get()
        self.assertEqual(
            consentimento.origem, "convite_primeiro_acesso")
        self.assertEqual(consentimento.papel, "aluno")
        self.assertEqual(
            consentimento.cod_registro,
            self.dados["a"]["aluno"].cod_aluno)
        self.assertEqual(consentimento.versao,
                         settings.ERP_PRIVACIDADE_VERSAO)
        self.assertEqual(consentimento.ator_rotulo, "maria.lgpd")
        self.assertTrue(consentimento.aceito)

    def test_onboarding_sem_ciencia_recusa_e_pular_nao_consente(self):
        aluno = self.dados["a"]["aluno"]
        usuario = get_user_model().objects.create_user(
            "aluno-onboarding", password="x")
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.completar(
                self.academia_a, "aluno", aluno.cod_aluno,
                {"nome": "MariaA"}, usuario)
        onboarding.adiar_lembrete(
            self.academia_a, "aluno", aluno.cod_aluno, usuario)
        self.assertEqual(ConsentimentoTitular.objects.count(), 0)
        onboarding.completar(
            self.academia_a, "aluno", aluno.cod_aluno,
            {"nome": "MariaA", "ciencia_privacidade": "on"},
            usuario)
        consentimento = ConsentimentoTitular.objects.get()
        self.assertEqual(consentimento.origem, "onboarding")
        self.assertEqual(consentimento.ator_rotulo,
                         "aluno-onboarding")

    def test_sem_tabela_0009_avisa_honestamente(self):
        with patch.object(lgpd, "tabelas_disponiveis",
                          return_value=False):
            with self.assertRaises(lgpd.ErroLgpd) as erro:
                lgpd.solicitar_exclusao(
                    self.academia_a, "aluno",
                    self.dados["a"]["aluno"].cod_aluno,
                    self.admin_a)
        self.assertIn("0009", str(erro.exception))


class ExportacaoTests(Fase6Base):
    def test_aluno_exporta_so_os_proprios_dados(self):
        client, _ = self.entrar_titular("aluno", "a")
        resposta = client.get(
            reverse("exportar_meus_dados", args=["json"]))
        self.assertEqual(resposta.status_code, 200)
        dados = json.loads(resposta.content)
        self.assertEqual(dados["cadastro"]["email"],
                         "mariaa@exemplo.com")
        self.assertEqual(len(dados["pagamentos"]), 1)
        texto = resposta.content.decode()
        self.assertNotIn("mariab@exemplo.com", texto)
        self.assertNotIn("MariaB", texto)
        csv_resposta = client.get(
            reverse("exportar_meus_dados", args=["csv"]))
        self.assertIn("mariaa@exemplo.com",
                      csv_resposta.content.decode())
        self.assertNotIn("mariab@exemplo.com",
                         csv_resposta.content.decode())

    def test_exportacao_servico_recusa_outro_tenant(self):
        with self.assertRaises(lgpd.ErroLgpd):
            lgpd.exportar_titular(
                "aluno", self.dados["b"]["aluno"].cod_aluno,
                self.academia_a.pk)

    def test_admin_exporta_so_a_academia_dele(self):
        resposta = self.client.get(
            reverse("exportar_academia", args=["json"]))
        self.assertEqual(resposta.status_code, 200)
        texto = resposta.content.decode()
        self.assertIn("mariaa@exemplo.com", texto)
        self.assertNotIn("mariab@exemplo.com", texto)

    def test_aluno_nao_exporta_academia_e_dono_nao_entra(self):
        client, _ = self.entrar_titular("aluno", "a")
        self.assertEqual(client.get(
            reverse("exportar_academia", args=["json"])
        ).status_code, 403)
        with override_settings(
                PLATFORM_OWNER_USERNAMES=("jonathan-dono",)):
            dono = get_user_model().objects.create_user(
                "jonathan-dono", password="x")
            client_dono = Client()
            session = client_dono.session
            session["user_id"] = dono.pk
            session["username"] = dono.username
            session["papel"] = "dono_plataforma"
            session.save()
            client_dono.cookies[settings.SESSION_COOKIE_NAME] = (
                session.session_key)
            self.assertEqual(client_dono.get(
                reverse("meus_dados")).status_code, 403)
            self.assertEqual(client_dono.get(
                reverse("exportar_academia", args=["json"])
            ).status_code, 403)


class ExclusaoTests(Fase6Base):
    def test_solicitar_nao_apaga_e_admin_aprova_anonimizando(self):
        client, usuario = self.entrar_titular("aluno", "a")
        aluno = self.dados["a"]["aluno"]
        pagamento = self.dados["a"]["pagamento"]
        resposta = client.post(reverse("meus_dados"), {
            "acao": "solicitar_exclusao", "motivo": "quero sair"})
        self.assertEqual(resposta.status_code, 302)
        solicitacao = SolicitacaoTitular.objects.get()
        self.assertEqual(solicitacao.status, "pendente")
        aluno.refresh_from_db()
        self.assertEqual(aluno.nome, "MariaA")

        resposta = self.client.post(reverse("meus_dados"), {
            "acao": "aprovar",
            "solicitacao_id": solicitacao.pk})
        self.assertEqual(resposta.status_code, 302)
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.status, "concluida")
        self.assertIsNotNone(solicitacao.concluido_em)
        aluno.refresh_from_db()
        self.assertEqual(aluno.nome, "Titular anonimizado")
        self.assertEqual(aluno.sobrenome, "")
        self.assertIsNone(aluno.documento)
        self.assertIsNone(aluno.id_auth)
        self.assertEqual(aluno.status, "false")
        # Financeiro retido, sem identificador.
        # Valor lido como texto: o decimal espelhado nao
        # quantiza no SQLite de teste (no PostgreSQL e numeric).
        from django.db.models import CharField
        from django.db.models.functions import Cast
        valor = PagamentoEspelho.objects.annotate(
            v=Cast("valor", CharField())).filter(
                pk=pagamento.pk).values_list("v", flat=True).get()
        self.assertEqual(float(valor), 100.0)
        pagamento.refresh_from_db(fields=["status", "email",
                                          "mp_payment_id"])
        self.assertEqual(pagamento.status, "approved")
        self.assertEqual(pagamento.mp_payment_id, "mp-a")
        self.assertNotIn("mariaa", pagamento.email)
        # Conta desativada e anonimizada; auditoria com trilha.
        usuario.refresh_from_db()
        self.assertFalse(usuario.is_active)
        self.assertNotIn("mariaa", usuario.email)
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="lgpd_exclusao_concluida",
            academia=self.academia_a).exists())
        # Outra academia intacta.
        outro = self.dados["b"]["aluno"]
        outro.refresh_from_db()
        self.assertEqual(outro.nome, "MariaB")

    def test_admin_de_outra_academia_nao_decide(self):
        client, _ = self.entrar_titular("aluno", "a")
        client.post(reverse("meus_dados"), {
            "acao": "solicitar_exclusao"})
        solicitacao = SolicitacaoTitular.objects.get()
        admin_b = Client()
        self.entrar(self.admin_b, self.academia_b, client=admin_b)
        admin_b.post(reverse("meus_dados"), {
            "acao": "aprovar", "solicitacao_id": solicitacao.pk})
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.status, "pendente")
        aluno = self.dados["a"]["aluno"]
        aluno.refresh_from_db()
        self.assertEqual(aluno.nome, "MariaA")

    def test_recusa_registra_motivo_sem_anonimizar(self):
        client, _ = self.entrar_titular("aluno", "a")
        client.post(reverse("meus_dados"), {
            "acao": "solicitar_exclusao"})
        solicitacao = SolicitacaoTitular.objects.get()
        self.client.post(reverse("meus_dados"), {
            "acao": "recusar", "solicitacao_id": solicitacao.pk,
            "motivo": "Mensalidade em aberto."})
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.status, "recusada")
        self.assertEqual(solicitacao.decisao_motivo,
                         "Mensalidade em aberto.")
        aluno = self.dados["a"]["aluno"]
        aluno.refresh_from_db()
        self.assertEqual(aluno.nome, "MariaA")


class RetencaoTests(Fase6Base):
    def test_dry_run_nao_apaga_e_aplicar_respeita_retidos(self):
        antiga = timezone.now() - timedelta(days=400)
        NotificacaoEspelho.objects.create(
            destinatario_papel="aluno",
            destinatario_codigo=self.dados["a"]["aluno"].cod_aluno,
            tipo="teste", titulo="Velha", mensagem="oi", lida=True,
            criado_em=antiga, academia_id=self.academia_a.pk)
        ConvitePrimeiroAcesso.objects.create(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.dados["a"]["aluno"].cod_aluno,
            nome="", email="velho@exemplo.com",
            token_hash="0" * 64,
            status=ConvitePrimeiroAcesso.Status.EXPIRADO,
            expira_em=antiga)
        auditoria = AuditoriaPlataforma.objects.create(
            academia=self.academia_a, acao="antiga")
        AuditoriaPlataforma.objects.filter(
            pk=auditoria.pk).update(
                criado_em=timezone.now()
                - timedelta(days=2000))
        saida = StringIO()
        call_command("retencao_dados", stdout=saida)
        self.assertIn("Dry-run: nada foi apagado", saida.getvalue())
        self.assertTrue(NotificacaoEspelho.objects.filter(
            titulo="Velha").exists())
        saida = StringIO()
        call_command("retencao_dados", "--aplicar", stdout=saida)
        self.assertFalse(NotificacaoEspelho.objects.filter(
            titulo="Velha").exists())
        self.assertFalse(ConvitePrimeiroAcesso.objects.filter(
            email="velho@exemplo.com").exists())
        # Auditoria alem do prazo continua retida.
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="antiga").exists())


class LogEstruturadoTests(SimpleTestCase):
    def test_mascara_email_e_token(self):
        texto = mascarar(
            "falha para maria@exemplo.com token=abc123segredo")
        self.assertNotIn("maria@exemplo.com", texto)
        self.assertNotIn("abc123segredo", texto)

    def test_formato_json(self):
        registro = logging.LogRecord(
            "aluno", logging.WARNING, __file__, 1,
            "evento operacional", (), None)
        dados = json.loads(FormatadorJson().format(registro))
        self.assertEqual(dados["nivel"], "WARNING")
        self.assertEqual(dados["mensagem"], "evento operacional")
