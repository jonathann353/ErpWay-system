"""Testes Pacote 4: H04 Pix orfao e H05/H06 corridas.

Concorrencia simulada sobre mocks/SQLite: intencao vencida
reconcilia com o provedor falso, importacao revalida dentro da
trava e onboarding recusa transicao fora da maquina de estados.
Nenhum Pix, e-mail ou banco real.
"""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .dominios.academia import importacao, onboarding
from .dominios.core import base
from .dominios.pagamentos import pix as pix_mod
from .dominios.pagamentos import servicos as pagamentos_servicos
from .models_espelho import AlunoEspelho, PlanoEspelho
from .models_plataforma import (
    Academia,
    ConferenciaCadastro,
    LoteImportacao,
)
from .tests_b01 import DuasAcademiasBase
from .tests_importacao import ImportacaoBase

CPF_VALIDO = "529.982.247-25"


def _fakes():
    # Import local: importar no topo registraria de novo as
    # classes de teste do modulo B06 nesta suite.
    from .tests_b06_b07 import FakeSupabaseComEstado, sdk_pix

    return FakeSupabaseComEstado, sdk_pix


class PixOrfaoBase(DuasAcademiasBase):
    def setUp(self):
        super().setUp()
        aluno = self.dados["a"]["aluno"]
        self.cod_aluno = aluno.cod_aluno
        self.usuario_aluno = get_user_model().objects.create_user(
            "aluno-pacote4", password="senha-teste")
        aluno.id_auth = self.usuario_aluno.pk
        aluno.save(update_fields=["id_auth"])
        self.client_aluno = Client()
        session = self.client_aluno.session
        session.update({
            "user_id": self.usuario_aluno.pk,
            "username": self.usuario_aluno.username,
            "papel": "aluno",
            "cod_aluno": self.cod_aluno,
            "academia_id": self.academia_a.pk,
        })
        session.save()
        self.client_aluno.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)

    def referencia(self, geracao=0):
        return pix_mod.referencia(
            self.academia_a.pk, self.cod_aluno,
            pix_mod.competencia_atual(),
            self.dados["a"]["plano"].pk, 100.0, geracao=geracao)

    def intencao(self, idade_segundos, geracao=0):
        return {
            "aluno": self.cod_aluno,
            "email": "mariaa@exemplo.com",
            "valor": 100.0,
            "status": pix_mod.STATUS_INTENCAO,
            "mp_payment_id": pix_mod.mp_id_intencao(
                self.referencia(geracao)),
            "qr_code": None,
            "qr_code_base64": None,
            "academia_id": self.academia_a.pk,
            "criado_em": (
                timezone.now()
                - timedelta(seconds=idade_segundos)).isoformat(),
        }

    def criar_pix(self, supabase, sdk):
        with patch.object(base, "sdk", sdk), \
                patch.object(base, "supabase", supabase), \
                patch.object(
                    base, "_modulo_ativo", return_value=True), \
                patch.object(
                    pagamentos_servicos, "plano_atual_do_aluno",
                    return_value={
                        "Cod_plano": self.dados["a"]["plano"].pk,
                        "valor_mensalidade": 100}), \
                patch.object(
                    base, "_linha",
                    return_value={
                        "nome": "MariaA", "sobrenome": "Silva",
                        "email": "mariaa@exemplo.com",
                        "academia_id": self.academia_a.pk}), \
                patch.object(base, "_notificar"):
            return self.client_aluno.post(
                reverse("criar_pagamento_pix",
                        args=[self.cod_aluno]),
                {"nome": "MariaA Silva",
                 "email": "mariaa@exemplo.com",
                 "identificationType": "CPF",
                 "identificationNumber": CPF_VALIDO},
                HTTP_X_REQUESTED_WITH="fetch")

    def busca(self, sdk, resultados, status=200):
        sdk.payment.return_value.search.return_value = {
            "status": status,
            "response": {"results": resultados},
        }

    def pagamento_provedor(self, status="pending",
                           mp_id="mp-reconciliado", valor=100.0,
                           geracao=0):
        return {
            "id": mp_id,
            "status": status,
            "external_reference": self.referencia(geracao),
            "transaction_amount": valor,
            "point_of_interaction": {"transaction_data": {
                "qr_code": "qr-reconciliado",
                "qr_code_base64": ""}},
        }


class PixIntencaoOrfaTests(PixOrfaoBase):
    def test_intencao_fresca_e_concorrencia_409(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase([self.intencao(idade_segundos=5)])
        sdk = sdk_pix()
        resposta = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 409)
        sdk.payment.return_value.create.assert_not_called()
        sdk.payment.return_value.search.assert_not_called()

    def test_orfa_sem_pix_no_provedor_libera_e_gera(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase([self.intencao(idade_segundos=3600)])
        sdk = sdk_pix(mp_id="mp-novo")
        self.busca(sdk, [])
        resposta = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()["mp_payment_id"], "mp-novo")
        linhas = supabase.tabelas["pagamentos"]
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0]["status"], "pending")

    def test_orfa_com_qr_no_provedor_adota_sem_segundo_qr(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase([self.intencao(idade_segundos=3600)])
        sdk = sdk_pix()
        pagamento = self.pagamento_provedor()
        from datetime import timedelta

        from django.utils import timezone
        pagamento["date_of_expiration"] = (
            timezone.now() + timedelta(minutes=20)).isoformat()
        self.busca(sdk, [pagamento])
        resposta = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(
            resposta.json()["mp_payment_id"], "mp-reconciliado")
        self.assertEqual(
            resposta.json()["qr_code"], "qr-reconciliado")
        sdk.payment.return_value.create.assert_not_called()
        linhas = supabase.tabelas["pagamentos"]
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0]["status"], "pending")
        self.assertEqual(linhas[0]["qr_code"], "qr-reconciliado")

    def test_orfa_aprovada_no_provedor_bloqueia_mensalidade(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase([self.intencao(idade_segundos=3600)])
        sdk = sdk_pix()
        self.busca(sdk, [self.pagamento_provedor(
            status="approved")])
        resposta = self.criar_pix(supabase, sdk)
        self.assertNotEqual(resposta.status_code, 200)
        self.assertIn("já consta como paga", resposta.json()["error"])
        sdk.payment.return_value.create.assert_not_called()
        linha = supabase.tabelas["pagamentos"][0]
        self.assertEqual(linha["status"], "approved")
        self.assertIsNotNone(linha.get("data_pagamento"))

    def test_orfa_terminal_avanca_geracao(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase([self.intencao(idade_segundos=3600)])
        sdk = sdk_pix(mp_id="mp-depois")
        self.busca(sdk, [self.pagamento_provedor(
            status="cancelled")])
        resposta = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 200)
        payload = sdk.payment.return_value.create.call_args.args[0]
        self.assertEqual(
            payload["external_reference"], self.referencia(1))

    def test_busca_inconclusiva_nao_libera_nem_cria(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase([self.intencao(idade_segundos=3600)])
        sdk = sdk_pix()
        sdk.payment.return_value.search.side_effect = (
            ConnectionError("rede"))
        resposta = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 502)
        sdk.payment.return_value.create.assert_not_called()
        linhas = supabase.tabelas["pagamentos"]
        self.assertEqual(len(linhas), 1)
        self.assertEqual(
            linhas[0]["status"], pix_mod.STATUS_INTENCAO)

    def test_timeout_na_criacao_nao_libera_intencao(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase()
        sdk = sdk_pix()
        sdk.payment.return_value.create.side_effect = (
            TimeoutError("timeout"))
        self.busca(sdk, [])
        resposta = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 502)
        linhas = supabase.tabelas["pagamentos"]
        self.assertEqual(len(linhas), 1)
        self.assertEqual(
            linhas[0]["status"], pix_mod.STATUS_INTENCAO)

    def test_timeout_com_pix_nascido_adota_qr(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase()
        sdk = sdk_pix()
        sdk.payment.return_value.create.side_effect = (
            TimeoutError("timeout"))
        self.busca(sdk, [self.pagamento_provedor()])
        resposta = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(
            resposta.json()["qr_code"], "qr-reconciliado")
        linha = supabase.tabelas["pagamentos"][0]
        self.assertEqual(linha["status"], "pending")
        self.assertEqual(
            linha["mp_payment_id"], "mp-reconciliado")

    def test_recusa_explicita_libera_intencao(self):
        FakeSupabase, sdk_pix = _fakes()
        supabase = FakeSupabase()
        sdk = sdk_pix()
        sdk.payment.return_value.create.return_value = {
            "status": 400,
            "response": {"message": "payer email invalid",
                         "cause": []},
        }
        resposta = self.criar_pix(supabase, sdk)
        self.assertNotEqual(resposta.status_code, 200)
        self.assertEqual(supabase.tabelas["pagamentos"], [])
        sdk.payment.return_value.search.assert_not_called()


class ImportacaoCorridaTests(ImportacaoBase):
    def test_revalida_dentro_da_trava_contra_limite(self):
        # Simula a importacao concorrente que comitou enquanto
        # esta esperava a trava da academia: o aluno dela ja
        # ocupa a vaga quando a validacao roda dentro.
        original = Academia.limite_alunos_ativos
        validar_real = importacao.validar
        inseriu = []

        def validar_com_concorrente(academia, linhas):
            if not inseriu:
                inseriu.append(True)
                AlunoEspelho.objects.create(
                    nome="Concorrente", sobrenome="Um",
                    email="concorrente@exemplo.com",
                    telefone="51900000000",
                    cod_instrutor_id=self.dados["a"][
                        "instrutor"].cod_instrutor,
                    cod_plano_id=self.dados["a"]["plano"].pk,
                    status="true", academia_id=academia.pk)
            return validar_real(academia, linhas)

        try:
            Academia.limite_alunos_ativos = property(
                lambda self: 2)
            linhas, arquivo_hash = self.linhas()
            from .dominios.academia.importacao import gravacao
            with patch.object(
                    gravacao, "validar",
                    side_effect=validar_com_concorrente):
                with self.assertRaises(
                        importacao.ErroImportacao) as ctx:
                    importacao.importar(
                        self.academia_a, linhas, arquivo_hash,
                        "planilha.csv", self.admin_a)
            self.assertIn("Limite do plano", str(ctx.exception))
        finally:
            Academia.limite_alunos_ativos = original
        self.assertFalse(LoteImportacao.objects.exists())
        self.assertFalse(AlunoEspelho.objects.filter(
            email="joao@exemplo.com").exists())

    def test_colisao_global_email_recusa_clara_sem_lote(self):
        # Aluno de outra academia com o mesmo e-mail: unique
        # global nao derruba com erro cru nem revela a academia.
        conteudo = (
            "tipo;codigo_origem;nome;email;telefone;status;plano;"
            "instrutor\n"
            "aluno;OUTRO;Maria Clone;mariab@exemplo.com;"
            "51966665555;ativo;Plano A;Igor A\n")
        linhas, arquivo_hash = self.linhas(conteudo)
        with self.assertRaises(importacao.ErroImportacao) as ctx:
            importacao.importar(
                self.academia_a, linhas, arquivo_hash, "x.csv",
                self.admin_a)
        self.assertIn("e-mail", str(ctx.exception))
        self.assertNotIn("Academia B", str(ctx.exception))
        self.assertFalse(LoteImportacao.objects.exists())

    def test_reimportar_nao_duplica_divida(self):
        self.importar_base()
        lote2 = self.importar_base()
        self.assertEqual(
            Decimal(lote2.conferencia["dividas_abertas"]),
            Decimal("0"))
        self.assertEqual(
            AlunoEspelho.objects.filter(
                email="joao@exemplo.com").count(), 1)

    def test_slug_plano_concorrente_tenta_sufixo(self):
        PlanoEspelho.objects.create(
            slug="novo-mensal", nome="Outro", duracao_meses=1,
            valor_mensal=90, academia_id=self.academia_b.pk)
        lote = self.importar_base()
        slug = PlanoEspelho.objects.filter(
            academia_id=self.academia_a.pk, nome="Novo Mensal"
        ).values_list("slug", flat=True).first()
        self.assertNotEqual(slug, "novo-mensal")
        self.assertTrue(lote.pk)


class OnboardingCorridaTests(ImportacaoBase):
    def setUp(self):
        super().setUp()
        self.importar_base()
        self.aluno = AlunoEspelho.objects.get(
            email="joao@exemplo.com")
        from .models_espelho import InstrutorEspelho
        self.instrutor = InstrutorEspelho.objects.get(
            email="paula@exemplo.com")
        User = get_user_model()
        self.usuario_aluno = User.objects.create_user(
            "joao-pacote4", password="senha-teste")
        self.usuario_instrutor = User.objects.create_user(
            "paula-pacote4", password="senha-teste")

    def completar(self, **extra):
        dados = {
            "nome": "Joao", "sobrenome": "Novo",
            "documento": "52998224725",
            "data_nascimento": "1990-05-10",
            "telefone": "51977776666",
            "email": "joao@exemplo.com",
            "ciencia_privacidade": "on",
        }
        dados.update(extra)
        return onboarding.completar(
            self.academia_a, "aluno", self.aluno.cod_aluno, dados,
            self.usuario_aluno)

    def validar_tudo(self):
        conferencia = self.completar()
        onboarding.ok_instrutor(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, self.usuario_instrutor)
        return onboarding.validar_admin(
            self.academia_a, conferencia.pk, self.admin_a)

    def test_sinalizar_validado_recusa(self):
        self.validar_tudo()
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.sinalizar(
                self.academia_a, self.aluno.cod_aluno,
                self.instrutor.cod_instrutor, "Tarde demais",
                self.usuario_instrutor)
        conferencia = ConferenciaCadastro.objects.get(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.aluno.cod_aluno)
        self.assertEqual(conferencia.estado, "validado")

    def test_completar_apos_validado_reabre_fila(self):
        self.validar_tudo()
        conferencia = self.completar(
            email="joao.trocado@exemplo.com")
        self.assertEqual(conferencia.estado, "completado")
        self.assertEqual(
            conferencia.email_pendente,
            "joao.trocado@exemplo.com")
        self.assertIsNone(conferencia.validado_em)
        self.assertIn(
            conferencia.pk,
            [item["conferencia"].pk
             for item in onboarding.fila(self.academia_a)])

    def test_completar_sem_mudanca_mantem_validado(self):
        self.validar_tudo()
        conferencia = self.completar()
        self.assertEqual(conferencia.estado, "validado")

    def test_completar_apos_ok_exige_ok_de_novo(self):
        self.completar()
        onboarding.ok_instrutor(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, self.usuario_instrutor)
        conferencia = self.completar(
            email="joao.outro@exemplo.com")
        self.assertEqual(conferencia.estado, "completado")
        self.assertIsNone(conferencia.ok_em)
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.validar_admin(
                self.academia_a, conferencia.pk, self.admin_a)

    def test_ok_e_sinalizar_repetidos_recusam(self):
        self.completar()
        onboarding.ok_instrutor(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, self.usuario_instrutor)
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.ok_instrutor(
                self.academia_a, self.aluno.cod_aluno,
                self.instrutor.cod_instrutor,
                self.usuario_instrutor)
        onboarding.sinalizar(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, "Plano errado",
            self.usuario_instrutor)
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.sinalizar(
                self.academia_a, self.aluno.cod_aluno,
                self.instrutor.cod_instrutor, "De novo",
                self.usuario_instrutor)
        with self.assertRaises(onboarding.ErroOnboarding):
            onboarding.validar_admin(
                self.academia_a,
                ConferenciaCadastro.objects.get(
                    academia=self.academia_a, papel="aluno",
                    cod_registro=self.aluno.cod_aluno).pk,
                self.admin_a)

    def test_validar_lote_pula_sinalizado_na_corrida(self):
        conferencia = self.completar()
        onboarding.ok_instrutor(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, self.usuario_instrutor)
        onboarding.sinalizar(
            self.academia_a, self.aluno.cod_aluno,
            self.instrutor.cod_instrutor, "Divergencia",
            self.usuario_instrutor)
        validados, recusados = onboarding.validar_lote_admin(
            self.academia_a, self.admin_a)
        self.assertEqual(validados, 0)
        conferencia.refresh_from_db()
        self.assertEqual(conferencia.estado, "sinalizado")
