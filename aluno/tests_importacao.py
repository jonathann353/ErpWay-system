"""Testes importador + onboarding.

Previa nao grava, duplicado/erro barra, reimportar nao duplica,
desfazer so sem movimentacao, tenant/limite/trial respeitados e
fila pendente -> completado -> OK instrutor -> validado admin,
com sensivel aguardando o admin. Mocks/SQLite, nada real.
"""

import io
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .dominios.academia import importacao

from .dominios.academia import onboarding
from aluno.models_espelho import (
    AlunoEspelho,
    InstrutorEspelho,
    PagamentoEspelho,
    PlanoEspelho,
)
from aluno.models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    ConferenciaCadastro,
    LoteImportacao,
)

from .tests_b01 import DuasAcademiasBase

CSV_BASE = (
    "tipo;codigo_origem;nome;sobrenome;email;telefone;documento;"
    "status;plano;instrutor;valor_mensal;proximo_vencimento;"
    "divida_aberta;num_confef;funcao\n"
    "instrutor;INST-NOVO;Paula Nova;;paula@exemplo.com;"
    "51988887777;;ativo;;;;;;999-G/RS;Musculacao\n"
    "plano;PLANO-NOVO;Novo Mensal;;;;;ativo;;;120,00;;;;\n"
    "aluno;ALU-NOVO;Joao;Novo;joao@exemplo.com;51977776666;;"
    "ativo;PLANO-NOVO;INST-NOVO;;10;50,00;;\n"
)


def arquivo_csv(conteudo=CSV_BASE, nome="planilha.csv"):
    return SimpleUploadedFile(
        nome, conteudo.encode("utf-8"), content_type="text/csv")


class ImportacaoBase(DuasAcademiasBase):
    def linhas(self, conteudo=CSV_BASE):
        linhas, arquivo_hash = importacao.ler_arquivo(
            arquivo_csv(conteudo))
        return linhas, arquivo_hash

    def importar_base(self):
        linhas, arquivo_hash = self.linhas()
        return importacao.importar(
            self.academia_a, linhas, arquivo_hash, "planilha.csv",
            self.admin_a, "admin-a")


class PreviaTests(ImportacaoBase):
    def test_previa_nao_grava_e_resume(self):
        linhas, _ = self.linhas()
        previa = importacao.validar(self.academia_a, linhas)
        self.assertEqual(previa["erros"], [])
        self.assertEqual(previa["resumo"]["novos"], 3)
        self.assertFalse(AlunoEspelho.objects.filter(
            email="joao@exemplo.com").exists())
        self.assertFalse(LoteImportacao.objects.exists())
        campos = {p["campo"] for p in previa["pendencias"]}
        self.assertIn("documento", campos)

    def test_erros_duplicado_plano_instrutor_e_valor(self):
        conteudo = CSV_BASE + (
            "aluno;ALU-2;Joao;Clone;joao@exemplo.com;"
            "51977776666;;ativo;PLANO-QUE-NAO-EXISTE;"
            "INST-QUE-NAO-EXISTE;;32;abc;;\n"
            "plano;PLANO-ZERO;Zero;;;;;ativo;;;0;;;;\n")
        linhas, _ = self.linhas(conteudo)
        previa = importacao.validar(self.academia_a, linhas)
        campos = {e["campo"] for e in previa["erros"]}
        self.assertTrue(
            {"email", "telefone", "plano", "instrutor",
             "proximo_vencimento", "divida_aberta",
             "valor_mensal"} <= campos)
        with self.assertRaises(importacao.ErroImportacao):
            importacao.importar(
                self.academia_a, linhas, "hash", "x.csv",
                self.admin_a)
        self.assertFalse(LoteImportacao.objects.exists())

    def test_duplicado_contra_academia(self):
        conteudo = (
            "tipo;codigo_origem;nome;email;telefone;status;plano;"
            "instrutor\n"
            "aluno;OUTRO;Maria Clone;mariaa@exemplo.com;"
            "51966665555;ativo;Plano A;Igor A\n")
        linhas, _ = self.linhas(conteudo)
        previa = importacao.validar(self.academia_a, linhas)
        self.assertIn("email", {e["campo"] for e in previa["erros"]})

    def test_papel_cadastro_minimo_cria_plano_e_pendencias(self):
        conteudo = (
            "tipo;nome;telefone;plano;valor_mensal;"
            "proximo_vencimento;status\n"
            "aluno;Seu Jose;51955554444;Mensal Papel;99,90;5;"
            "ativo\n")
        # Unico instrutor candidato e o da academia A? Ha um por
        # academia; o da A resolve com pendencia.
        linhas, arquivo_hash = self.linhas(conteudo)
        previa = importacao.validar(self.academia_a, linhas)
        self.assertEqual(previa["erros"], [])
        lote = importacao.importar(
            self.academia_a, linhas, arquivo_hash, "papel.csv",
            self.admin_a)
        aluno = AlunoEspelho.objects.get(nome="Seu", sobrenome="Jose")
        self.assertEqual(aluno.academia_id, self.academia_a.pk)
        self.assertTrue(aluno.email.endswith(
            "@pendente.erpway.local"))
        self.assertEqual(
            PlanoEspelho.objects.filter(
                pk=aluno.cod_plano_id).values_list(
                    "nome", flat=True).first(), "Mensal Papel")
        conferencia = ConferenciaCadastro.objects.get(
            academia=self.academia_a, papel="aluno",
            cod_registro=aluno.cod_aluno)
        self.assertIn("email", conferencia.campos_pendentes)
        self.assertEqual(lote.conferencia["alunos_ativos"], 2)

    def test_xlsx_abas(self):
        from openpyxl import Workbook
        livro = Workbook()
        aba = livro.active
        aba.title = "instrutores"
        aba.append(["codigo_origem", "nome", "email", "telefone",
                    "status"])
        aba.append(["INST-X", "Xenia", "xenia@exemplo.com",
                    "51944443333", "ativo"])
        aba = livro.create_sheet("planos")
        aba.append(["codigo_origem", "nome", "valor_mensal"])
        aba.append(["PLANO-X", "Plano X", 80])
        aba = livro.create_sheet("alunos")
        aba.append(["codigo_origem", "nome", "email", "telefone",
                    "status", "plano", "instrutor"])
        aba.append(["ALU-X", "Xavier", "xavier@exemplo.com",
                    "51933332222", "ativo", "PLANO-X", "INST-X"])
        memoria = io.BytesIO()
        livro.save(memoria)
        linhas, _ = importacao.ler_arquivo(SimpleUploadedFile(
            "planilha.xlsx", memoria.getvalue()))
        previa = importacao.validar(self.academia_a, linhas)
        self.assertEqual(previa["erros"], [])
        self.assertEqual(previa["resumo"]["por_tipo"],
                         {"instrutor": 1, "plano": 1, "aluno": 1})

    def test_limite_tamanho_e_formato(self):
        with self.assertRaises(importacao.ErroImportacao):
            importacao.ler_arquivo(SimpleUploadedFile(
                "x.csv", b"x" * (importacao.TAMANHO_MAXIMO + 1)))
        with self.assertRaises(importacao.ErroImportacao):
            importacao.ler_arquivo(SimpleUploadedFile(
                "x.pdf", b"%PDF-1.4"))


class GravacaoTests(ImportacaoBase):
    def test_importa_lote_conferencia_e_auditoria(self):
        lote = self.importar_base()
        aluno = AlunoEspelho.objects.get(email="joao@exemplo.com")
        self.assertEqual(aluno.academia_id, self.academia_a.pk)
        self.assertEqual(aluno.codigo_origem, "ALU-NOVO")
        self.assertEqual(aluno.lote_importacao_id, lote.pk)
        self.assertIsNone(aluno.id_auth)
        self.assertEqual(lote.conferencia["alunos_ativos"], 2)
        self.assertEqual(
            Decimal(lote.conferencia["soma_mensalidades"]),
            Decimal("220.00"))
        self.assertEqual(
            Decimal(lote.conferencia["dividas_abertas"]),
            Decimal("50.00"))
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="importacao_realizada",
            entidade_id=str(lote.pk)).exists())
        self.assertTrue(ConferenciaCadastro.objects.filter(
            academia=self.academia_a, papel="aluno",
            cod_registro=aluno.cod_aluno,
            estado="pendente").exists())
        # Outra academia intacta.
        self.assertFalse(AlunoEspelho.objects.filter(
            academia_id=self.academia_b.pk,
            email="joao@exemplo.com").exists())

    def test_reimportar_idempotente(self):
        self.importar_base()
        lote2 = self.importar_base()
        self.assertEqual(AlunoEspelho.objects.filter(
            email="joao@exemplo.com").count(), 1)
        self.assertEqual(lote2.contagens["ja_existentes"], 3)
        self.assertEqual(lote2.contagens["novos"], 0)

    def test_desfazer_sem_movimentacao(self):
        lote = self.importar_base()
        importacao.desfazer_lote(
            self.academia_a, lote, self.admin_a)
        self.assertFalse(AlunoEspelho.objects.filter(
            email="joao@exemplo.com").exists())
        self.assertFalse(InstrutorEspelho.objects.filter(
            email="paula@exemplo.com").exists())
        self.assertTrue(AlunoEspelho.objects.filter(
            email="mariaa@exemplo.com").exists())
        lote.refresh_from_db()
        self.assertEqual(lote.status, "desfeito")

    def test_desfazer_com_movimentacao_recusa(self):
        lote = self.importar_base()
        aluno = AlunoEspelho.objects.get(email="joao@exemplo.com")
        PagamentoEspelho.objects.create(
            aluno_id=aluno.cod_aluno, email=aluno.email,
            valor=120, status="pending", mp_payment_id="mp-novo",
            academia_id=self.academia_a.pk)
        with self.assertRaises(importacao.ErroImportacao):
            importacao.desfazer_lote(
                self.academia_a, lote, self.admin_a)
        self.assertTrue(AlunoEspelho.objects.filter(
            email="joao@exemplo.com").exists())

    def test_limite_do_plano_bloqueia(self):
        self.academia_a.plano_saas = "Essencial"
        self.academia_a.save(update_fields=["plano_saas"])
        # Limite 100: forca com muitos ativos importados de uma vez
        # nao; usa limite configuravel via plano desconhecido nao.
        # Aqui prova a conta com limite baixo monkeypatch simples.
        original = Academia.limite_alunos_ativos
        try:
            Academia.limite_alunos_ativos = property(
                lambda self: 1)
            linhas, _ = self.linhas()
            previa = importacao.validar(self.academia_a, linhas)
            self.assertIn(
                "limite", {e["campo"] for e in previa["erros"]})
        finally:
            Academia.limite_alunos_ativos = original

    def test_trial_vencido_nao_importa(self):
        self.academia_a.status = Academia.Status.TRIAL
        self.academia_a.trial_termina_em = (
            timezone.now() - timedelta(days=1))
        self.academia_a.save()
        linhas, arquivo_hash = self.linhas()
        with self.assertRaises(importacao.ErroImportacao):
            importacao.importar(
                self.academia_a, linhas, arquivo_hash, "x.csv",
                self.admin_a)
        self.assertFalse(LoteImportacao.objects.exists())


class OnboardingTests(ImportacaoBase):
    def setUp(self):
        super().setUp()
        self.importar_base()
        self.aluno = AlunoEspelho.objects.get(
            email="joao@exemplo.com")
        self.instrutor = InstrutorEspelho.objects.get(
            email="paula@exemplo.com")
        User = get_user_model()
        self.usuario_aluno = User.objects.create_user(
            "joao-aluno", password="senha-teste-123")
        self.usuario_instrutor = User.objects.create_user(
            "paula-instrutora", password="senha-teste-123")

    def test_fluxo_completar_ok_validar_com_sensivel(self):
        conferencia = onboarding.completar(
            self.academia_a, "aluno", self.aluno.cod_aluno, {
                "nome": "Joao", "sobrenome": "Novo",
                "documento": "52998224725",
                "data_nascimento": "1990-05-10",
                "telefone": "51977776666",
                "email": "joao.novo@exemplo.com",
                "ciencia_privacidade": "on",
            }, self.usuario_aluno)
        self.assertEqual(conferencia.estado, "completado")
        self.aluno.refresh_from_db()
        # Sensivel nao sobrescreve antes do admin.
        self.assertEqual(self.aluno.email, "joao@exemplo.com")
        self.assertIsNone(self.aluno.documento)
        self.assertEqual(
            conferencia.email_pendente, "joao.novo@exemplo.com")
        # Admin nao valida sem OK do instrutor.
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.validar_admin(
                self.academia_a, conferencia.pk, self.admin_a)
        # Outro instrutor nao da OK.
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.ok_instrutor(
                self.academia_a, self.aluno.cod_aluno,
                self.dados["a"]["instrutor"].cod_instrutor,
                self.usuario_instrutor)
        onboarding.ok_instrutor(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, self.usuario_instrutor)
        conferencia = onboarding.validar_admin(
            self.academia_a, conferencia.pk, self.admin_a)
        self.assertEqual(conferencia.estado, "validado")
        self.aluno.refresh_from_db()
        self.assertEqual(self.aluno.email, "joao.novo@exemplo.com")
        self.assertEqual(self.aluno.documento, "52998224725")
        self.assertIsNotNone(conferencia.validado_em)

    def test_sinalizar_resolver_devolver(self):
        onboarding.completar(
            self.academia_a, "aluno", self.aluno.cod_aluno, {
                "nome": "Joao", "documento": "52998224725",
                "data_nascimento": "1990-05-10",
                "telefone": "51977776666",
                "email": "joao@exemplo.com",
                "ciencia_privacidade": "on",
            }, self.usuario_aluno)
        conferencia = onboarding.sinalizar(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, "Plano errado",
            self.usuario_instrutor)
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.validar_admin(
                self.academia_a, conferencia.pk, self.admin_a)
        conferencia = onboarding.resolver_ou_devolver(
            self.academia_a, conferencia.pk, "devolver",
            self.admin_a)
        self.assertEqual(conferencia.estado, "pendente")

    def test_pular_nao_trava_e_instrutor_completa(self):
        conferencia = onboarding.adiar_lembrete(
            self.academia_a, "aluno", self.aluno.cod_aluno,
            self.usuario_aluno)
        self.assertEqual(conferencia.estado, "pendente")
        self.assertIsNotNone(conferencia.lembrete_adiado_em)
        conferencia = onboarding.completar(
            self.academia_a, "instrutor",
            self.instrutor.cod_instrutor, {
                "nome": "Paula Nova", "telefone": "51988887777",
                "email": "paula@exemplo.com",
                "num_confef": "999-G/RS", "funcao": "Musculacao",
                "ciencia_privacidade": "on",
            }, self.usuario_instrutor)
        self.assertEqual(conferencia.estado, "completado")
        validados, recusados = onboarding.validar_lote_admin(
            self.academia_a, self.admin_a)
        self.assertEqual((validados, recusados), (1, []))


class TelaTests(ImportacaoBase):
    def test_admin_previa_confirma_e_modelo(self):
        resposta = self.client.get(reverse("importacao"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Importação e conferência")
        resposta = self.client.get(reverse("importacao_modelo"))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("tipo;codigo_origem",
                      resposta.content.decode())
        resposta = self.client.post(reverse("importacao"), {
            "acao": "previa", "planilha": arquivo_csv()})
        self.assertContains(resposta, "nada gravado ainda")
        token = resposta.context["token_previa"]
        self.assertFalse(AlunoEspelho.objects.filter(
            email="joao@exemplo.com").exists())
        resposta = self.client.post(reverse("importacao"), {
            "acao": "confirmar", "token_previa": token})
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(AlunoEspelho.objects.filter(
            email="joao@exemplo.com").exists())

    def test_papeis_nao_cruzam(self):
        User = get_user_model()
        aluno_user = User.objects.create_user(
            "aluno-tela", password="senha-teste-123")
        aluno = self.dados["a"]["aluno"]
        aluno.id_auth = aluno_user.pk
        aluno.save(update_fields=["id_auth"])
        client = Client()
        session = client.session
        session.update({
            "user_id": aluno_user.pk, "username": "aluno-tela",
            "papel": "aluno", "academia_id": self.academia_a.pk,
            "cod_aluno": aluno.cod_aluno})
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = \
            session.session_key
        self.assertEqual(
            client.get(reverse("importacao")).status_code, 403)
        self.assertEqual(
            client.get(reverse("conferencia_instrutor"))
            .status_code, 403)
        resposta = client.get(reverse("completar_cadastro"), follow=True)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Complete seu cadastro")
