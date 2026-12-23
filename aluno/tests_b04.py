"""Testes B04: trial vencido somente leitura, flags e limite.

Decisao de Jonathan: trial vencido le, nao opera. Academia A em
trial vencido, academia B ativa; mocks/SQLite, nada real.
"""

import json
from decimal import Decimal
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from aluno import views

from .dominios.plataforma import plataforma
from aluno.dominios.pagamentos import servicos as pagamentos_servicos
from aluno.dominios.core import base
from aluno.models_espelho import AlunoEspelho, PagamentoEspelho
from aluno.models_plataforma import Academia, ModuloAcademia

from .tests_b01 import DuasAcademiasBase

DONO = override_settings(PLATFORM_OWNER_USERNAMES=("jonathan-dono",))


class TrialVencidoBase(DuasAcademiasBase):
    def setUp(self):
        super().setUp()
        self.academia_a.status = Academia.Status.TRIAL
        self.academia_a.trial_termina_em = (
            timezone.now() - timedelta(days=1))
        self.academia_a.plano_saas = "Essencial"
        self.academia_a.save()
        User = get_user_model()
        self.usuario_aluno = User.objects.create_user(
            "aluno-a", password="SenhaForte123!")
        self.usuario_instrutor = User.objects.create_user(
            "instrutor-a", password="SenhaForte123!")
        aluno = self.dados["a"]["aluno"]
        aluno.id_auth = self.usuario_aluno.pk
        aluno.save(update_fields=["id_auth"])
        instrutor = self.dados["a"]["instrutor"]
        instrutor.id_auth_id = self.usuario_instrutor.pk
        instrutor.save(update_fields=["id_auth"])

    def sessao(self, usuario, papel, academia, **extra):
        client = Client()
        session = client.session
        session["user_id"] = usuario.pk
        session["username"] = usuario.username
        session["papel"] = papel
        session["academia_id"] = academia.pk
        session["academia_nome"] = academia.nome
        session.update(extra)
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)
        return client


class SomenteLeituraTests(TrialVencidoBase):
    def test_admin_le_com_banner_e_nao_escreve(self):
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(base, "_api_dados",
                             side_effect=self.api_dados):
            resposta = self.client.get(reverse("dashboard"))
            self.assertEqual(resposta.status_code, 200)
            self.assertContains(
                resposta, "Período de teste encerrado")
            self.assertContains(resposta, "somente leitura")
            for url, dados in (
                    (reverse("cadastrar_aluno"), {
                        "nome": "Novo",
                        "email": "novo@exemplo.com",
                        "Cod_instrutor": self.dados["a"][
                            "instrutor"].cod_instrutor}),
                    (reverse("gerenciar_plano"), {
                        "nome": "Plano X", "valor_mensal": "10"}),
                    (reverse("agendar_aula_experimental"), {
                        "nome": "Visita", "cod_instrutor": 1,
                        "data_aula": "2026-12-24",
                        "hora_aula": "10:00"}),
                    (reverse("enviar_convite_primeiro_acesso",
                             args=["aluno", self.dados["a"][
                                 "aluno"].cod_aluno]), {})):
                r = self.client.post(url, dados)
                self.assertEqual(r.status_code, 302)
        self.assertFalse(AlunoEspelho.objects.filter(
            email="novo@exemplo.com").exists())

    def test_aluno_le_e_nao_marca_exercicio_nem_paga(self):
        aluno = self.dados["a"]["aluno"]
        exercicio = self.dados["a"]["exercicio"]
        exercicio.concluido = False
        exercicio.save(update_fields=["concluido"])
        client = self.sessao(
            self.usuario_aluno, "aluno", self.academia_a,
            cod_aluno=aluno.cod_aluno)
        with patch.object(base, "supabase", self.fake_tudo()):
            r = client.post(
                reverse("atualizar_status",
                        args=[aluno.cod_aluno,
                              exercicio.cod_exercicio]),
                {"status": "on"})
            self.assertEqual(r.status_code, 302)
            r = client.post(
                reverse("criar_pagamento_pix",
                        args=[aluno.cod_aluno]), {},
                HTTP_X_REQUESTED_WITH="fetch")
            self.assertEqual(r.status_code, 403)
            self.assertIn("somente leitura", r.json()["error"])
            r = client.post(
                reverse("cancelar_pagamento_pix",
                        args=[aluno.cod_aluno, "mp-a"]))
            self.assertEqual(r.status_code, 403)
        exercicio.refresh_from_db()
        self.assertFalse(exercicio.concluido)

    def test_instrutor_nao_cria_treino_nem_avaliacao(self):
        instrutor = self.dados["a"]["instrutor"]
        client = self.sessao(
            self.usuario_instrutor, "instrutor", self.academia_a,
            cod_instrutor=instrutor.cod_instrutor)
        for url in (reverse("adicionar_treino"),
                    reverse("adicionar_exercicios_ao_treino"),
                    reverse("salvar_avaliacao",
                            args=[instrutor.cod_instrutor])):
            r = client.post(url, {})
            self.assertEqual(r.status_code, 302)

    def test_webhook_reconcilia_pagamento_ja_gerado(self):
        pagamento = PagamentoEspelho.objects.create(
            aluno_id=self.dados["a"]["aluno"].cod_aluno,
            email="mariaa@exemplo.com", valor=Decimal("100.00"),
            status="pending", mp_payment_id="mp-pendente-a",
            academia_id=self.academia_a.pk)
        with patch.object(
                pagamentos_servicos, "assinatura_webhook_valida",
                return_value=True), \
                patch.object(
                    base, "sdk",
                    MagicMock(**{"payment.return_value.get.return_value":
                                 {"response": {
                                     "status": "approved"}}})), \
                patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(
                    views.escritas_orm, "atualizar_status_pagamento",
                    side_effect=lambda mp_id, status, fb:
                    PagamentoEspelho.objects.filter(
                        mp_payment_id=mp_id).update(status=status)):
            r = Client().post(
                reverse("webhook_mercadopago"),
                data=json.dumps({"data": {"id": "mp-pendente-a"}}),
                content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            PagamentoEspelho.objects.filter(pk=pagamento.pk)
            .values_list("status", flat=True).first(), "approved")

    def test_outra_academia_ativa_nao_e_afetada(self):
        client = Client()
        self.entrar(self.admin_b, self.academia_b, client=client)
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(base, "_api_dados",
                             side_effect=self.api_dados):
            resposta = client.get(reverse("dashboard"))
        self.assertEqual(resposta.status_code, 200)
        self.assertNotContains(
            resposta, "Período de teste encerrado")

    def test_suspensa_continua_bloqueada(self):
        self.academia_a.status = Academia.Status.SUSPENSA
        self.academia_a.save(update_fields=["status"])
        resposta = self.client.get(reverse("dashboard"))
        self.assertEqual(resposta.status_code, 403)
        self.assertContains(
            resposta, "suspensa", status_code=403)


@DONO
class DonoTrialTests(TrialVencidoBase):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.dono = User.objects.create_user(
            "jonathan-dono", password="SenhaForte123!")
        session = self.client.session
        session["user_id"] = self.dono.pk
        session["username"] = self.dono.username
        session["papel"] = "dono_plataforma"
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)

    def test_kpi_alerta_e_uso_refletem_trial_vencido(self):
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.context["kpis"]["trial"], 0)
        self.assertEqual(
            resposta.context["kpis"]["trial_vencido"], 1)
        self.assertContains(resposta, "Trial vencido")
        self.assertContains(resposta, "somente leitura")
        resumo = [r for r in resposta.context["resumos"]
                  if r["academia"].pk == self.academia_a.pk][0]
        self.assertEqual(resumo["uso_alunos_ativos"], 1)
        self.assertEqual(resumo["limite_alunos_ativos"], 100)

    def test_prorrogar_e_converter_reabrem_operacao(self):
        self.client.post(
            reverse("dono_academia_status",
                    args=[self.academia_a.pk]),
            {"acao": "prorrogar_trial", "motivo": "combinado"})
        self.academia_a.refresh_from_db()
        self.assertFalse(self.academia_a.somente_leitura)
        self.academia_a.trial_termina_em = (
            timezone.now() - timedelta(days=1))
        self.academia_a.save(update_fields=["trial_termina_em"])
        self.assertTrue(self.academia_a.somente_leitura)
        self.client.post(
            reverse("dono_academia_status",
                    args=[self.academia_a.pk]),
            {"acao": "ativar", "motivo": ""})
        self.academia_a.refresh_from_db()
        self.assertEqual(
            self.academia_a.status, Academia.Status.ATIVA)
        self.assertFalse(self.academia_a.somente_leitura)

    def test_modulo_nao_implementado_nao_liga(self):
        self.client.post(
            reverse("dono_academia_modulo",
                    args=[self.academia_a.pk, "cartao_recorrente"]),
            {"ativo": "1"})
        self.academia_a.refresh_from_db()
        self.assertFalse(
            self.academia_a.modulo_ativo("cartao_recorrente"))


class FlagsLimiteTests(TrialVencidoBase):
    def setUp(self):
        super().setUp()
        self.academia_a.status = Academia.Status.ATIVA
        self.academia_a.save(update_fields=["status"])

    def test_pix_desligado_bloqueia_e_ligado_permite(self):
        aluno = self.dados["a"]["aluno"]
        client = self.sessao(
            self.usuario_aluno, "aluno", self.academia_a,
            cod_aluno=aluno.cod_aluno)
        ModuloAcademia.objects.create(
            academia=self.academia_a, modulo="pix_manual",
            ativo=False)
        with patch.object(base, "supabase", self.fake_tudo()):
            r = client.post(
                reverse("criar_pagamento_pix",
                        args=[aluno.cod_aluno]), {},
                HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(r.status_code, 403)
        self.assertIn("desativado", r.json()["error"])
        ModuloAcademia.objects.filter(
            academia=self.academia_a,
            modulo="pix_manual").update(ativo=True)
        with patch.object(base, "supabase", self.fake_tudo()):
            r = client.post(
                reverse("criar_pagamento_pix",
                        args=[aluno.cod_aluno]),
                {"nome": "Maria", "email": "mariaa@exemplo.com",
                 "identificationNumber": "123"},
                HTTP_X_REQUESTED_WITH="fetch")
        # Passou da trava da flag: recusa agora e dado invalido.
        self.assertEqual(r.status_code, 400)

    def test_limite_bloqueia_novo_ativo_sem_tocar_existentes(self):
        with patch.dict(
                plataforma.LIMITES_ALUNOS_ATIVOS_PLANO,
                {"Essencial": 1}):
            with patch.object(base, "supabase", self.fake_tudo()), \
                    patch.object(base, "_api_dados",
                                 side_effect=self.api_dados):
                r = self.client.post(
                    reverse("cadastrar_aluno"), {
                        "nome": "Novo",
                        "email": "novo@exemplo.com",
                        "Cod_instrutor": self.dados["a"][
                            "instrutor"].cod_instrutor,
                        "status": "true"})
                self.assertEqual(r.status_code, 302)
                # Inativo pode cadastrar: limite e de ativos.
                with patch.object(
                        views.escritas_orm, "criar_aluno",
                        side_effect=lambda dados, fb:
                        AlunoEspelho.objects.create(
                            nome=dados["nome"],
                            email=dados["email"],
                            documento="docreserva2",
                            cod_instrutor_id=dados["Cod_instrutor"],
                            status="false",
                            academia_id=self.academia_a.pk
                        ).cod_aluno):
                    self.client.post(
                    reverse("cadastrar_aluno"), {
                        "nome": "Reserva",
                        "email": "reserva@exemplo.com",
                        "Cod_instrutor": self.dados["a"][
                            "instrutor"].cod_instrutor,
                        "status": "false"})
        self.assertFalse(AlunoEspelho.objects.filter(
            email="novo@exemplo.com").exists())
        self.assertTrue(AlunoEspelho.objects.filter(
            email="reserva@exemplo.com").exists())
        self.dados["a"]["aluno"].refresh_from_db()
        self.assertEqual(self.dados["a"]["aluno"].status, "true")

    def test_limite_bloqueia_ativacao(self):
        reserva = AlunoEspelho.objects.create(
            nome="Reserva", documento="docreserva",
            email="reserva@exemplo.com", telefone="51",
            cod_instrutor_id=self.dados["a"][
                "instrutor"].cod_instrutor,
            status="false", academia_id=self.academia_a.pk)
        with patch.dict(
                plataforma.LIMITES_ALUNOS_ATIVOS_PLANO,
                {"Essencial": 1}):
            with patch.object(base, "supabase", self.fake_tudo()), \
                    patch.object(base, "_api_dados",
                                 side_effect=self.api_dados):
                self.client.post(
                    reverse("editar_aluno",
                            args=[reserva.cod_aluno]),
                    {"nome": "Reserva", "status": "true"})
        reserva.refresh_from_db()
        self.assertEqual(reserva.status, "false")
