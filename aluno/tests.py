"""Testes de fumaca da Fase 0.

Cobrem as rotas e regras que nao podem regredir na modularizacao, sempre
com mocks: nenhum teste chama Supabase, Mercado Pago ou a API Flask real.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import get_resolver, reverse

from aluno import views


class FakeQuery:
    """Query encadeavel minima no formato usado pelo cliente Supabase."""

    def __init__(self, data=None):
        self.data = data or []
        self.inserido = None
        self.atualizado = None

    def select(self, *args, **kwargs):
        return self

    def insert(self, payload):
        self.inserido = payload
        return self

    def update(self, payload):
        self.atualizado = payload
        return self

    def eq(self, *args, **kwargs):
        return self

    def in_(self, *args, **kwargs):
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def single(self):
        return self

    def execute(self):
        return SimpleNamespace(data=self.data)


class FakeSupabase:
    def __init__(self, dados_por_tabela=None):
        self.dados_por_tabela = dados_por_tabela or {}
        self.queries = {}

    def table(self, nome):
        query = FakeQuery(self.dados_por_tabela.get(nome, []))
        self.queries[nome] = query
        return query


def sessao(client, papel, **extra):
    session = client.session
    session["user_id"] = 1
    session["username"] = "teste"
    session["papel"] = papel
    session.update(extra)
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key


class RotasPublicasEPapeisTests(SimpleTestCase):
    def test_login_e_cadastro_abrem_sem_sessao(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/register/").status_code, 200)

    def test_dashboard_exige_login(self):
        resposta = self.client.get("/dashboard/")
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/")

    def test_aluno_nao_ve_perfil_de_outro_aluno(self):
        sessao(self.client, "aluno", cod_aluno=5)
        self.assertEqual(self.client.get("/perfil/6/").status_code, 403)

    def test_admin_nao_entra_no_perfil_do_aluno(self):
        sessao(self.client, "admin")
        self.assertEqual(self.client.get("/perfil/5/").status_code, 403)

    def test_dashboard_instrutor_sem_codigo_redireciona_para_a_propria(self):
        sessao(self.client, "instrutor", cod_instrutor=2)
        resposta = self.client.get("/instrutor/dashboard/")
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, "/dashboard_instrutor/2/")

    def test_dashboard_instrutor_sem_codigo_e_sem_sessao_de_instrutor_403(self):
        sessao(self.client, "aluno", cod_aluno=5)
        self.assertEqual(self.client.get("/instrutor/dashboard/").status_code, 403)

    def test_buscar_e_filtrar_nao_quebram(self):
        sessao(self.client, "admin")
        for rota in ("/buscar/", "/filtrar/"):
            resposta = self.client.get(rota)
            self.assertEqual(resposta.status_code, 302)
            self.assertEqual(resposta.url, "/dashboard/")

    def test_dashboard_admin_renderiza_com_dependencias_mockadas(self):
        sessao(self.client, "admin")
        resposta_api = SimpleNamespace(status_code=200, json=lambda: {"dados": []})
        buscas = {
            "alunos": resposta_api,
            "instrutores": resposta_api,
            "pagamentos": SimpleNamespace(data=[]),
            "avaliacoes": SimpleNamespace(data=[]),
            "agenda": SimpleNamespace(data=[]),
            "planos": [],
        }
        with patch.object(views, "_paralelo", return_value=buscas), \
                patch.object(views, "_linhas_supabase", return_value={}):
            resposta = self.client.get("/dashboard/")
        self.assertEqual(resposta.status_code, 200)


class NomesDeRotasTests(SimpleTestCase):
    def test_nomes_de_rotas_sao_unicos_e_reversiveis(self):
        nomes = [padrao.name for padrao in get_resolver().url_patterns[0].url_patterns if padrao.name]
        self.assertEqual(len(nomes), len(set(nomes)))
        self.assertEqual(reverse("dashboard_instrutor_sem_codigo"), "/instrutor/dashboard/")
        self.assertEqual(reverse("dashboard_instrutor", kwargs={"cod_instrutor": 2}), "/dashboard_instrutor/2/")


class WebhookTests(SimpleTestCase):
    def test_webhook_sem_assinatura_e_recusado(self):
        resposta = self.client.post(
            "/webhook/",
            data=json.dumps({"data": {"id": "123"}}),
            content_type="application/json",
        )
        self.assertEqual(resposta.status_code, 401)

    def test_webhook_sem_id_e_recusado(self):
        resposta = self.client.post(
            "/webhook/", data="{}", content_type="application/json")
        self.assertEqual(resposta.status_code, 400)


class PixTests(SimpleTestCase):
    def test_pix_usa_valor_do_plano_e_ignora_valor_do_post(self):
        sessao(self.client, "aluno", cod_aluno=5)
        sdk = MagicMock()
        sdk.payment.return_value.create.return_value = {
            "response": {
                "id": 999,
                "status": "pending",
                "point_of_interaction": {
                    "transaction_data": {
                        "qr_code": "codigo-teste",
                        "qr_code_base64": "",
                    }
                },
            }
        }
        supabase = FakeSupabase()
        with patch.object(views, "sdk", sdk), \
                patch.object(views, "supabase", supabase), \
                patch.object(
                    views, "plano_atual_do_aluno",
                    return_value={"Cod_plano": 1, "valor_mensalidade": 350}), \
                patch.object(
                    views, "_linha",
                    return_value={"nome": "Aluno", "sobrenome": "Teste",
                                  "email": "aluno@example.com"}), \
                patch.object(
                    views, "_cancelar_pix_pendentes_do_aluno",
                    return_value=(True, None)), \
                patch.object(views, "_notificar"):
            resposta = self.client.post(
                "/pagamento/5/",
                data={
                    "nome": "Aluno Teste",
                    "email": "aluno@example.com",
                    "identificationType": "CPF",
                    "identificationNumber": "529.982.247-25",
                    "valor": "1",
                },
                HTTP_X_REQUESTED_WITH="fetch",
            )

        self.assertEqual(resposta.status_code, 200)
        payload = sdk.payment.return_value.create.call_args.args[0]
        self.assertEqual(payload["transaction_amount"], 350.0)
        self.assertEqual(resposta.json()["valor"], 350.0)
        self.assertEqual(supabase.queries["pagamentos"].inserido["valor"], 350.0)

    def test_cancelar_pix_aprovado_e_recusado_sem_chamar_mercado_pago(self):
        sessao(self.client, "aluno", cod_aluno=5)
        sdk = MagicMock()
        supabase = FakeSupabase({
            "pagamentos": [{
                "aluno": 5, "status": "approved", "mp_payment_id": "999",
                "valor": 350,
            }]
        })
        with patch.object(views, "sdk", sdk), \
                patch.object(views, "supabase", supabase):
            resposta = self.client.post("/pagamento/5/cancelar/999/")

        self.assertEqual(resposta.status_code, 400)
        sdk.payment.return_value.update.assert_not_called()

    def test_aluno_nao_cancela_pix_de_outro_aluno(self):
        sessao(self.client, "aluno", cod_aluno=6)
        resposta = self.client.post("/pagamento/5/cancelar/999/")
        self.assertEqual(resposta.status_code, 403)


class StatusTests(SimpleTestCase):
    def test_status_desconhecido_nao_vira_ativo(self):
        for valor in (None, "", "None", "qualquer"):
            self.assertIsNone(views.status_bool(valor))
        self.assertEqual(views.status_texto(None), "Sem status")
        self.assertIs(views.status_bool("False"), False)
        self.assertIs(views.status_bool(True), True)
