"""Testes de fumaca da Fase 0.

Cobrem as rotas e regras que nao podem regredir na modularizacao, sempre
com mocks: nenhum teste chama Supabase nem Mercado Pago real.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import get_resolver, reverse

from aluno import views

from .dominios.core import escritas_orm
from .dominios.core.escritas_orm import academia as escritas_academia
from .dominios.core.escritas_orm import base as escritas_base
from .dominios.core.escritas_orm import contas as escritas_contas

from .dominios.core import leituras_orm
from .dominios.core.leituras_orm import base as leituras_base
from .dominios.core.leituras_orm import contas as leituras_contas

from .dominios.plataforma import plataforma
from aluno.dominios.pagamentos import servicos as pagamentos_servicos
from aluno.dominios.core import base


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

    def is_(self, *args, **kwargs):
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
    def test_login_abre_e_cadastro_publico_esta_fechado(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        resposta = self.client.get("/register/")
        self.assertEqual(resposta.status_code, 410)
        self.assertContains(resposta, "Acesso por convite",
                            status_code=410)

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
        buscas = {
            "alunos": [],
            "instrutores": [],
            "pagamentos": [],
            "avaliacoes": [],
            "agenda": [],
            "planos": [],
        }
        with patch.object(base, "_paralelo", return_value=buscas), \
                patch.object(base, "_linhas_supabase", return_value={}):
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
        with patch.object(base, "sdk", sdk), \
                patch.object(base, "supabase", supabase), \
                patch.object(
                    pagamentos_servicos, "plano_atual_do_aluno",
                    return_value={"Cod_plano": 1, "valor_mensalidade": 350}), \
                patch.object(
                    base, "_linha",
                    return_value={"nome": "Aluno", "sobrenome": "Teste",
                                  "email": "aluno@example.com"}), \
                patch.object(
                    pagamentos_servicos, "_cancelar_pix_pendentes",
                    return_value=(True, None)), \
                patch.object(base, "_notificar"):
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
        # B06: referencia deterministica e chave de idempotencia
        # estavel no provedor; valor vem do plano, nao do POST.
        self.assertTrue(payload["external_reference"].startswith(
            "erpway-v1-"))
        self.assertTrue(payload["external_reference"].endswith(
            "-35000"))
        opcoes = sdk.payment.return_value.create.call_args.args[1]
        cabecalhos = opcoes.custom_headers
        self.assertIn("x-idempotency-key", cabecalhos)

    def test_cancelar_pix_aprovado_e_recusado_sem_chamar_mercado_pago(self):
        sessao(self.client, "aluno", cod_aluno=5)
        sdk = MagicMock()
        supabase = FakeSupabase({
            "pagamentos": [{
                "aluno": 5, "status": "approved", "mp_payment_id": "999",
                "valor": 350,
            }]
        })
        with patch.object(base, "sdk", sdk), \
                patch.object(base, "supabase", supabase):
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


class LoginSegurancaTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def _login(self, usuario, username="maria", senha="errada"):
        supabase = FakeSupabase({"auth_user": [usuario] if usuario else []})
        with patch.object(base, "supabase", supabase):
            return self.client.post("/", {"username": username, "password": senha})

    def test_usuario_inexistente_e_senha_errada_mesma_mensagem(self):
        r1 = self._login(None)
        cache.clear()
        r2 = self._login({"id": 1, "username": "maria",
                          "password": make_password("certa"), "is_active": True})
        self.assertContains(r1, views.LOGIN_ERRO_GENERICO)
        self.assertContains(r2, views.LOGIN_ERRO_GENERICO)

    def test_conta_desativada_nao_entra_mesmo_com_senha_certa(self):
        resposta = self._login(
            {"id": 1, "username": "maria", "is_superuser": True,
             "password": make_password("certa"), "is_active": False},
            senha="certa")
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, views.LOGIN_ERRO_GENERICO)
        self.assertNotIn("papel", self.client.session)

    @override_settings(LOGIN_MAX_TENTATIVAS=3, LOGIN_JANELA_SEGUNDOS=900)
    def test_forca_bruta_bloqueia_apos_limite(self):
        for _ in range(3):
            self.assertEqual(self._login(None).status_code, 200)
        resposta = self._login(None)
        self.assertEqual(resposta.status_code, 429)
        self.assertContains(resposta, views.LOGIN_BLOQUEIO, status_code=429)


class PdfEscapeTests(SimpleTestCase):
    def test_pdf_aluno_com_markup_no_nome_e_observacao(self):
        pdf = views._pdf_relatorio_aluno(
            {"nome": "A & B <i>Teste</i>", "sobrenome": "<b>X</b>",
             "email": "a&b@example.com", "telefone": "<script>"},
            [{"tipo_treino": "Peito <b>", "data_inicio": "2026-12-22",
              "objetivo": "Forca & massa", "observacoes": "<i>obs</i>",
              "exercicios": [{"exercicio": "Supino & Cia", "serie": 3,
                              "repeticao": 10, "intervalo": "60s"}]}],
            [{"data_avaliacao": "2026-12-22", "peso": 80, "altura": 1.8,
              "imc": 24.7, "observacoes": "A & B <i>"}],
            None)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_pdf_instrutor_com_markup(self):
        pdf = views._pdf_relatorio_instrutor(
            {"nome": "Joao & <i>Maria</i>", "email": "a&b@example.com",
             "telefone": "123", "num_confef": "1<2", "funcao": "Danca & Luta"},
            [{"nome": "A & B", "sobrenome": "<i>X</i>",
              "email": "x@example.com", "telefone": "9", "status": True}],
            2, 1)
        self.assertTrue(pdf.startswith(b"%PDF"))


class FaturamentoTests(SimpleTestCase):
    def test_kpi_soma_todos_e_lista_mostra_so_recentes(self):
        sessao(self.client, "admin")
        pagamentos = [{"aluno": 1, "valor": 10, "status": "approved",
                       "criado_em": "2026-12-22"} for _ in range(60)]
        buscas = {"alunos": [], "instrutores": [],
                  "pagamentos": pagamentos,
                  "avaliacoes": [],
                  "agenda": [], "planos": []}
        with patch.object(base, "_paralelo", return_value=buscas), \
                patch.object(base, "_linhas_supabase", return_value={}):
            resposta = self.client.get("/dashboard/")
        self.assertEqual(resposta.context["faturamento_aprovado"], 600)
        self.assertEqual(resposta.context["qtd_aprovados"], 60)
        self.assertEqual(len(resposta.context["pagamentos_recentes"]), 50)

    def test_paginacao_busca_alem_da_primeira_pagina(self):
        linhas = [{"valor": 1, "status": "approved"} for _ in range(5)]

        class Query:
            def select(self, *a): return self
            def order(self, *a, **k): return self
            def range(self, inicio, fim):
                self.fatia = linhas[inicio:fim + 1]
                return self
            def execute(self):
                return SimpleNamespace(data=self.fatia)

        fake = SimpleNamespace(table=lambda nome: Query())
        with patch.object(base, "supabase", fake):
            self.assertEqual(len(views._todos_pagamentos_dashboard(2)), 5)


class AdminDjangoTests(SimpleTestCase):
    def test_rota_admin_do_django_nao_existe(self):
        sessao(self.client, "admin")
        self.assertEqual(self.client.get("/admin/").status_code, 404)


class PlataformaFundacaoTests(SimpleTestCase):
    """Especificacao executavel da fundacao multi-tenant (sem banco)."""

    def test_cinco_papeis_modelados_tres_ativos(self):
        self.assertEqual(len(plataforma.PAPEIS), 5)
        self.assertEqual(plataforma.PAPEIS_ATIVOS,
                         ("admin", "instrutor", "aluno"))

    def test_so_pix_manual_nasce_ligado_nos_pagamentos(self):
        modulos = plataforma.modulos_academia()
        self.assertTrue(plataforma.modulo_ativo(modulos, "pix_manual"))
        for metodo in ("pix_automatico", "cartao_recorrente",
                       "boleto_hibrido", "cartao_parcelado",
                       "baixa_manual", "regua_cobranca"):
            self.assertFalse(plataforma.modulo_ativo(modulos, metodo))

    def test_flag_liga_so_na_academia_que_contratou(self):
        academia_a = plataforma.modulos_academia({"cartao_recorrente": True})
        academia_b = plataforma.modulos_academia()
        self.assertTrue(plataforma.modulo_ativo(academia_a, "cartao_recorrente"))
        self.assertFalse(plataforma.modulo_ativo(academia_b, "cartao_recorrente"))

    def test_configuracao_padrao_e_sobreposicao_por_academia(self):
        padrao = plataforma.configuracao_academia()
        self.assertEqual(padrao["vencimento"], "aniversario_matricula")
        self.assertEqual(padrao["cadastro"], "convite")
        outra = plataforma.configuracao_academia(
            {"vencimento": "dia_fixo", "vencimento_dia_fixo": 10,
             "chave_inexistente": True})
        self.assertEqual(outra["vencimento_dia_fixo"], 10)
        self.assertNotIn("chave_inexistente", outra)
        self.assertEqual(plataforma.configuracao_academia()["vencimento"],
                         "aniversario_matricula")

    def test_isolamento_entre_academias(self):
        registro_a = {"cod_aluno": 1, "academia_id": 10}
        self.assertIs(plataforma.exigir_mesma_academia(10, registro_a),
                      registro_a)
        with self.assertRaises(plataforma.AcademiaDivergente):
            plataforma.exigir_mesma_academia(20, registro_a)
        with self.assertRaises(plataforma.AcademiaDivergente):
            plataforma.exigir_mesma_academia(10, None)
        registros = [registro_a, {"cod_aluno": 2, "academia_id": 20}]
        self.assertEqual(plataforma.filtrar_da_academia(10, registros),
                         [registro_a])


class AposentadoriaApiFlaskTests(SimpleTestCase):
    """Fase 4: ERP sem cliente, URL nem chave da antiga API."""

    def test_sem_cliente_url_nem_chave_da_api_antiga(self):
        self.assertFalse(hasattr(settings, "API_" + "FLASK_KEY"))
        for modulo in (base, views):
            for nome in ("api", "BASE_URL", "_api_" + "get",
                         "_api_" + "dados", "_api_" + "aluno",
                         "_api_" + "treinos_aluno",
                         "API_" + "TIMEOUT",
                         "API_" + "TIMEOUT_RETRY"):
                self.assertFalse(hasattr(modulo, nome), nome)

    def test_codigo_sem_chamada_para_o_servico_antigo(self):
        from pathlib import Path

        raiz = Path(settings.BASE_DIR)
        ofensores = []
        for pasta in ("aluno", "erpway"):
            for arquivo in (raiz / pasta).rglob("*.py"):
                texto = arquivo.read_text(encoding="utf-8")
                if ("api-" + "flask-academia" in texto
                        or "API_" + "FLASK" in texto
                        or "X-" + "API-Key" in texto):
                    ofensores.append(str(arquivo.relative_to(raiz)))
        self.assertEqual(ofensores, [])

    def test_dashboard_abre_sem_500_com_consultas_fora(self):
        sessao(self.client, "admin")
        erro = RuntimeError("banco fora")
        buscas = {
            "alunos": erro,
            "instrutores": erro,
            "pagamentos": [],
            "avaliacoes": [],
            "agenda": [],
            "planos": [],
        }
        with patch.object(base, "_paralelo", return_value=buscas), \
                patch.object(base, "_linhas_supabase", return_value={}):
            resposta = self.client.get("/dashboard/")
        self.assertEqual(resposta.status_code, 200)

    def test_fallback_treinos_formato_das_telas(self):
        fake = FakeSupabase({
            "treino": [{
                "cod_treino": 7, "cod_aluno": 5,
                "tipo_treino": "Peito", "academia_id": 3}],
            "exercicio": [{
                "cod_exercicio": 9, "cod_treino": 7,
                "exercicio": "Supino", "concluido": True,
                "academia_id": 3}],
        })
        with patch.object(base, "supabase", fake):
            dados = base._fallback_treinos_aluno(5)
        self.assertEqual(dados[0]["academia_id"], 3)
        self.assertEqual(dados[0]["treino"]["cod_treino"], 7)
        self.assertEqual(
            dados[0]["treino"]["exercicios"][0]["exercicio"],
            "Supino")

    def test_escrita_sem_orm_usa_fallback_uma_vez_so(self):
        # Sem ORM, cadastro cai para o insert direto no Supabase;
        # falha nao repete sozinha (nao duplica aluno).
        sessao(self.client, "admin")
        chamadas = []

        class QueryQueFalha(FakeQuery):
            def execute(self):
                chamadas.append(self.inserido)
                raise RuntimeError("banco fora")

        class SupabaseQueFalha:
            def table(self, nome):
                return QueryQueFalha()

        with patch.object(base, "supabase", SupabaseQueFalha()), \
                patch.object(base, "_linha",
                             return_value={"cod_instrutor": 1}):
            resposta = self.client.post("/cadastrar-aluno/", {
                "nome": "Teste", "email": "teste@exemplo.com",
                "Cod_instrutor": "1", "plano": "1",
            })
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(chamadas), 1)


class ConexaoOrmEModelsEspelhoTests(SimpleTestCase):
    """Fase 1: alias erp opcional e models espelho sem migration."""

    def test_sem_variaveis_nao_configura_alias_erp(self):
        from erpway.database import montar_configuracao_banco_erp

        self.assertIsNone(montar_configuracao_banco_erp({}))
        self.assertIsNone(montar_configuracao_banco_erp({
            "ERP_DB_HOST": "host.exemplo",
            "ERP_DB_NAME": "postgres",
            "ERP_DB_USER": "usuario",
        }))

    def test_com_variaveis_monta_postgresql_com_ssl(self):
        from erpway.database import montar_configuracao_banco_erp

        config = montar_configuracao_banco_erp({
            "ERP_DB_HOST": "host.exemplo",
            "ERP_DB_NAME": "postgres",
            "ERP_DB_USER": "usuario",
            "ERP_DB_PASSWORD": "segredo-de-teste",
        })
        self.assertEqual(config["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(config["PORT"], 5432)
        self.assertEqual(config["OPTIONS"]["sslmode"], "require")

    def test_porta_e_sslmode_invalidos_falham_claro(self):
        from erpway.database import montar_configuracao_banco_erp

        base = {
            "ERP_DB_HOST": "host.exemplo",
            "ERP_DB_NAME": "postgres",
            "ERP_DB_USER": "usuario",
            "ERP_DB_PASSWORD": "segredo-de-teste",
        }
        with self.assertRaises(ValueError):
            montar_configuracao_banco_erp({**base, "ERP_DB_PORT": "abc"})
        with self.assertRaises(ValueError):
            montar_configuracao_banco_erp({**base, "ERP_DB_SSLMODE": "talvez"})

    def test_models_espelho_sao_managed_false_nas_tabelas_vivas(self):
        from aluno.models_espelho import MODELS_ESPELHO

        tabelas = {model._meta.db_table for model in MODELS_ESPELHO}
        self.assertEqual(tabelas, {
            "aluno", "instrutor", "treino", "exercicio",
            "avaliacao_fisica", "planos", "pagamentos",
            "aulas_experimentais", "notificacoes",
        })
        for model in MODELS_ESPELHO:
            self.assertFalse(model._meta.managed, model.__name__)

    def test_colunas_de_caixa_mista_e_sem_fk(self):
        from aluno.models_espelho import AlunoEspelho, InstrutorEspelho

        self.assertEqual(
            AlunoEspelho._meta.get_field("cod_instrutor").column,
            "Cod_instrutor",
        )
        self.assertEqual(
            AlunoEspelho._meta.get_field("cod_plano").column, "Cod_plano")
        # aluno.ID_auth nao tem FK no DDL; instrutor.ID_auth tem.
        self.assertFalse(AlunoEspelho._meta.get_field("id_auth").is_relation)
        self.assertTrue(InstrutorEspelho._meta.get_field("id_auth").is_relation)

    def test_validar_conexao_sem_configuracao_falha_sem_segredo(self):
        from io import StringIO

        from django.core.management import call_command
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError) as ctx:
            call_command("validar_conexao_orm", stdout=StringIO())
        self.assertIn("ERP_DB_HOST", str(ctx.exception))


class LeiturasOrmTests(SimpleTestCase):
    """Fase 1: leituras ERP-only pelo ORM, com fallback Supabase."""

    def setUp(self):
        # Colunas pos-migration confirmadas (H01: sem confirmação
        # a leitura fecha; aqui o ORM é mockado).
        for cache in (leituras_base._coluna_tenant_cache,
                      leituras_base._coluna_sobrenome_cache,
                      leituras_base._coluna_validade_cache,
                      leituras_base._coluna_conversao_aula_cache):
            cache["existe"] = True
        self.addCleanup(
            lambda: [c.clear() for c in (
                leituras_base._coluna_tenant_cache,
                leituras_base._coluna_sobrenome_cache,
                leituras_base._coluna_validade_cache,
                leituras_base._coluna_conversao_aula_cache)])

    def test_sem_orm_configurado_usa_fallback_supabase(self):
        self.assertFalse(leituras_orm.orm_configurado())
        esperado = [{"id": 1, "nome": "Premium", "valor_mensal": 350}]
        self.assertEqual(
            leituras_orm.planos(lambda: esperado), esperado)

    def test_orm_normaliza_decimal_data_e_fk_para_formato_da_tela(self):
        from datetime import datetime, timezone
        from decimal import Decimal

        manager = MagicMock()
        manager.using.return_value.filter.return_value.order_by.return_value.values.return_value = [
            {"id": 7, "aluno_id": 5, "valor": Decimal("350.00"),
             "status": "approved",
             "criado_em": datetime(2026, 12, 22, 12, 0,
                                    tzinfo=timezone.utc)},
        ]
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.PagamentoEspelho, "objects", manager):
            linhas = leituras_orm.pagamentos_do_aluno(
                5, lambda: self.fail("fallback nao deveria rodar"))
        self.assertEqual(linhas[0]["aluno"], 5)
        self.assertNotIn("aluno_id", linhas[0])
        self.assertEqual(linhas[0]["valor"], 350.0)
        self.assertEqual(linhas[0]["criado_em"], "2026-12-22T12:00:00+00:00")
        manager.using.assert_called_once_with("erp")
        manager.using.return_value.filter.assert_called_once_with(aluno_id=5)

    def test_erro_no_orm_cai_para_supabase_sem_dado_velho(self):
        manager = MagicMock()
        manager.using.return_value.order_by.return_value.values.side_effect = (
            RuntimeError("banco fora"))
        esperado = [{"id": 1, "nome": "Premium"}]
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.PlanoEspelho, "objects", manager), \
                self.assertLogs("aluno.dominios.core.leituras_orm.base", level="WARNING") as logs:
            self.assertEqual(leituras_orm.planos(lambda: esperado), esperado)
        self.assertIn("fallback anterior", logs.output[0])

    def test_notificacoes_orm_respeita_destinatario_e_conta_nao_lidas(self):
        query = MagicMock()
        query.filter.return_value = query
        query.order_by.return_value.values.return_value = [
            {"id": 3, "lida": False, "titulo": "Novo aluno"}]
        # filter(lida=False) e a segunda chamada de filter na query.
        query.filter.side_effect = [query, MagicMock(count=lambda: 4)]
        manager = MagicMock()
        manager.using.return_value.filter.return_value = query
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.NotificacaoEspelho, "objects", manager):
            linhas, nao_lidas = leituras_orm.notificacoes_do_destinatario(
                "instrutor", 2, lambda: self.fail("sem fallback"))
        self.assertEqual([linha["id"] for linha in linhas], [3])
        self.assertEqual(nao_lidas, 4)
        manager.using.return_value.filter.assert_called_once_with(
            destinatario_papel="instrutor")

    def test_aulas_do_instrutor_filtra_pelo_proprio_codigo(self):
        manager = MagicMock()
        manager.using.return_value.filter.return_value.order_by.return_value.values.return_value = [
            {"id": 1, "cod_instrutor": 2, "nome": "Visitante"}]
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(
                    leituras_orm.AulaExperimentalEspelho, "objects", manager):
            linhas = leituras_orm.aulas_experimentais(
                lambda: self.fail("sem fallback"), cod_instrutor=2)
        self.assertEqual(linhas[0]["cod_instrutor"], 2)
        manager.using.return_value.filter.assert_called_once_with(
            cod_instrutor=2)

    def test_usuario_orm_le_auth_user_sem_coluna_extra(self):
        manager = MagicMock()
        manager.using.return_value.filter.return_value.values.return_value = [
            {"id": 1, "username": "maria", "password": "hash",
             "is_active": True, "is_superuser": False}]
        modelo = MagicMock()
        modelo.objects = manager
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_contas, "get_user_model",
                             return_value=modelo):
            usuario = leituras_orm.usuario_por_username(
                "maria", lambda: self.fail("sem fallback"))
        self.assertEqual(usuario["username"], "maria")
        campos = manager.using.return_value.filter.return_value.values.call_args.args
        self.assertNotIn("possui_pagamento", campos)


class LeiturasCompartilhadasOrmTests(SimpleTestCase):
    def setUp(self):
        for cache in (leituras_base._coluna_tenant_cache,
                      leituras_base._coluna_sobrenome_cache,
                      leituras_base._coluna_validade_cache,
                      leituras_base._coluna_conversao_aula_cache):
            cache["existe"] = True
        self.addCleanup(
            lambda: [c.clear() for c in (
                leituras_base._coluna_tenant_cache,
                leituras_base._coluna_sobrenome_cache,
                leituras_base._coluna_validade_cache,
                leituras_base._coluna_conversao_aula_cache)])

    """Fase 1: aluno/instrutor/treino/exercicio/avaliacao pelo ORM."""

    def _manager(self, linhas):
        manager = MagicMock()
        manager.using.return_value.order_by.return_value.values.return_value = linhas
        manager.using.return_value.filter.return_value.order_by.return_value.values.return_value = linhas
        return manager

    def test_alunos_orm_normaliza_fks_e_preserva_status_desconhecido(self):
        manager = self._manager([{
            "cod_aluno": 5, "nome": "Aluno", "status": None,
            "cod_instrutor_id": 2, "cod_plano_id": 1, "id_auth": 9,
        }])
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.AlunoEspelho, "objects", manager):
            linhas = leituras_orm.alunos(
                lambda: self.fail("fallback nao deveria rodar"))
        self.assertEqual(linhas[0]["Cod_instrutor"], 2)
        self.assertEqual(linhas[0]["Cod_plano"], 1)
        self.assertEqual(linhas[0]["ID_auth"], 9)
        self.assertIsNone(linhas[0]["status"])
        # Desconhecido nunca conta como ativo nem inativo.
        self.assertIsNone(views.status_bool(linhas[0]["status"]))
        self.assertEqual(views.status_texto(linhas[0]["status"]), "Sem status")

    def test_alunos_do_instrutor_filtra_so_os_dele_e_vazio_ok(self):
        manager = self._manager([])
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.AlunoEspelho, "objects", manager):
            self.assertEqual(
                leituras_orm.alunos_do_instrutor(
                    2, lambda: self.fail("sem fallback")), [])
        manager.using.return_value.filter.assert_called_once_with(
            cod_instrutor_id=2)

    def test_treinos_com_exercicios_no_formato_da_api(self):
        treinos = self._manager([{
            "cod_treino": 10, "tipo_treino": "Peito",
            "cod_aluno_id": 5, "cod_instrutor_id": 2,
            "data_inicio": "2026-12-22", "conclusao": None,
        }])
        exercicios = self._manager([{
            "cod_exercicio": 20, "cod_treino_id": 10,
            "exercicio": "Supino", "serie": 4, "repeticao": 10,
            "concluido": True,
        }])
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.TreinoEspelho, "objects", treinos), \
                patch.object(leituras_orm.ExercicioEspelho, "objects", exercicios):
            dados = leituras_orm.treinos_do_aluno_com_exercicios(
                5, lambda: self.fail("sem fallback"))
        treino = dados[0]["treino"]
        self.assertEqual(treino["cod_aluno"], 5)
        self.assertEqual(treino["cod_instrutor"], 2)
        self.assertEqual(treino["exercicios"][0]["cod_treino"], 10)
        self.assertTrue(treino["exercicios"][0]["concluido"])
        treinos.using.return_value.filter.assert_called_once_with(
            cod_aluno_id=5)
        exercicios.using.return_value.filter.assert_called_once_with(
            cod_treino_id__in=[10])

    def test_aluno_sem_treino_devolve_lista_vazia(self):
        treinos = self._manager([])
        exercicios = self._manager([])
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.TreinoEspelho, "objects", treinos), \
                patch.object(leituras_orm.ExercicioEspelho, "objects", exercicios):
            self.assertEqual(
                leituras_orm.treinos_do_aluno_com_exercicios(
                    5, lambda: self.fail("sem fallback")), [])
        exercicios.using.assert_not_called()

    def test_avaliacoes_orm_normaliza_decimal_data_e_vinculos(self):
        from datetime import date
        from decimal import Decimal

        manager = self._manager([{
            "id": 3, "cod_aluno_id": 5, "cod_instrutor_id": 2,
            "data_avaliacao": date(2026, 12, 22),
            "peso": Decimal("80.50"), "meta": Decimal("75"),
        }])
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(
                    leituras_orm.AvaliacaoFisicaEspelho, "objects", manager):
            linhas = leituras_orm.avaliacoes_do_aluno(
                5, lambda: self.fail("sem fallback"))
        self.assertEqual(linhas[0]["cod_aluno"], 5)
        self.assertEqual(linhas[0]["cod_instrutor"], 2)
        self.assertEqual(linhas[0]["peso"], 80.5)
        self.assertEqual(linhas[0]["data_avaliacao"], "2026-12-22")

    def test_erro_orm_em_leitura_compartilhada_cai_para_api(self):
        manager = MagicMock()
        manager.using.return_value.order_by.return_value.values.side_effect = (
            RuntimeError("banco fora"))
        esperado = [{"cod_aluno": 5, "status": "true"}]
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(leituras_orm.AlunoEspelho, "objects", manager), \
                self.assertLogs("aluno.dominios.core.leituras_orm.base", level="WARNING"):
            self.assertEqual(
                leituras_orm.alunos(lambda: esperado), esperado)

    def test_sem_orm_leitura_compartilhada_usa_caminho_anterior(self):
        esperado = [{"cod_instrutor": 2, "nome": "Instrutor"}]
        self.assertEqual(
            leituras_orm.instrutores(lambda: esperado), esperado)

    def test_codigo_por_id_auth_usa_campo_certo_por_tabela(self):
        instrutor = self._manager([{"cod_instrutor": 2, "id_auth_id": 9}])
        with patch.object(leituras_base, "orm_configurado", return_value=True), \
                patch.object(
                    leituras_orm.InstrutorEspelho, "objects", instrutor):
            codigo = leituras_orm.codigo_por_id_auth(
                "instrutor", 9, lambda: self.fail("sem fallback"))
        self.assertEqual(codigo, 2)
        instrutor.using.return_value.filter.assert_called_once_with(
            id_auth_id=9)


class EscritasOrmTests(SimpleTestCase):
    """Fase 1: escritas ERP-only pelo ORM, sem duplicar no fallback."""

    def _orm_ligado(self):
        return patch.multiple(
            escritas_base,
            orm_configurado=lambda: True,
            _conexao_disponivel=lambda: True,
            coluna_tenant_existe=lambda: True,
        )

    def test_sem_orm_plano_cria_pelo_supabase_com_slug_e_duracao(self):
        self.assertFalse(escritas_orm.orm_configurado())
        recebidos = []
        escritas_orm.salvar_plano(
            {"nome": "Plano Premium", "valor_mensal": 350.0,
             "matricula": 0.0},
            None, lambda dados: recebidos.append(dados))
        # Sem slug/duracao o insert seria recusado pelo DDL real.
        self.assertEqual(recebidos[0]["slug"], "plano-premium")
        self.assertEqual(recebidos[0]["duracao_meses"], 1)
        self.assertEqual(recebidos[0]["valor_mensal"], 350.0)

    def test_conexao_orm_fora_antes_da_escrita_cai_para_supabase(self):
        manager = MagicMock()
        with patch.object(escritas_base, "orm_configurado",
                          return_value=True), \
                patch.object(escritas_base, "_conexao_disponivel",
                             return_value=False), \
                patch.object(escritas_orm.AulaExperimentalEspelho,
                             "objects", manager):
            resultado = escritas_orm.agendar_aula_experimental(
                {"nome": "Visitante"}, lambda dados: "fallback")
        self.assertEqual(resultado, "fallback")
        manager.using.assert_not_called()

    def test_insercao_orm_que_falha_nao_repete_no_supabase(self):
        manager = MagicMock()
        manager.using.return_value.create.side_effect = OperationalError(
            "falha ambigua")
        fallback = MagicMock()
        with self._orm_ligado(), \
                patch.object(escritas_orm.AulaExperimentalEspelho,
                             "objects", manager), \
                self.assertLogs("aluno.dominios.core.escritas_orm.base",
                                level="WARNING") as logs:
            with self.assertRaises(OperationalError):
                escritas_orm.agendar_aula_experimental(
                    {"nome": "Visitante"}, fallback)
        fallback.assert_not_called()
        self.assertIn("sem fallback para nao duplicar", logs.output[0])

    def test_atualizacao_idempotente_que_falha_cai_para_supabase(self):
        manager = MagicMock()
        manager.using.return_value.filter.return_value.update.side_effect = (
            OperationalError("banco fora"))
        recebidos = []
        with self._orm_ligado(), \
                patch.object(escritas_orm.PagamentoEspelho,
                             "objects", manager), \
                self.assertLogs("aluno.dominios.core.escritas_orm.base", level="WARNING"):
            escritas_orm.atualizar_status_pagamento(
                "999", "approved",
                lambda dados: recebidos.append(dados))
        self.assertEqual(recebidos[0]["status"], "approved")
        self.assertIn("data_pagamento", recebidos[0])

    def test_registro_pix_idempotente_por_mp_payment_id(self):
        from decimal import Decimal

        manager = MagicMock()
        existente = SimpleNamespace(id=7, status="approved")
        manager.using.return_value.get_or_create.return_value = (
            existente, False)
        registro = {
            "aluno": 5, "email": "aluno@example.com", "valor": 350.0,
            "status": "pending", "mp_payment_id": "999",
            "qr_code": "codigo", "qr_code_base64": "",
        }
        with self._orm_ligado(), \
                patch.object(escritas_orm.PagamentoEspelho,
                             "objects", manager):
            resultado = escritas_orm.registrar_pagamento(
                registro, lambda dados: self.fail("sem fallback"))
        self.assertEqual(resultado, 7)
        chamada = manager.using.return_value.get_or_create.call_args
        self.assertEqual(chamada.kwargs["mp_payment_id"], "999")
        padroes = chamada.kwargs["defaults"]
        self.assertEqual(padroes["aluno_id"], 5)
        self.assertEqual(padroes["valor"], Decimal("350.0"))
        # Pendente nao prova pagamento: sem carimbo de pagamento.
        self.assertIsNone(padroes["data_pagamento"])
        manager.using.return_value.create.assert_not_called()

    def test_registro_pix_em_corrida_devolve_vencedor_da_chave_unica(self):
        from django.db import IntegrityError

        manager = MagicMock()
        manager.using.return_value.get_or_create.side_effect = (
            IntegrityError("unique"))
        manager.using.return_value.get.return_value = SimpleNamespace(
            id=8)
        with self._orm_ligado(), \
                patch.object(escritas_orm.PagamentoEspelho,
                             "objects", manager):
            resultado = escritas_orm.registrar_pagamento(
                {"aluno": 5, "email": "a@example.com", "valor": 10,
                 "status": "pending", "mp_payment_id": "111"},
                lambda dados: self.fail("sem fallback"))
        self.assertEqual(resultado, 8)

    def test_status_aprovado_carimba_e_pendente_nao(self):
        manager = MagicMock()
        atualizar = manager.using.return_value.filter.return_value.update
        with self._orm_ligado(), \
                patch.object(escritas_orm.PagamentoEspelho,
                             "objects", manager):
            escritas_orm.atualizar_status_pagamento(
                "999", "approved", lambda dados: self.fail("sem fallback"))
            escritas_orm.atualizar_status_pagamento(
                "999", "pending", lambda dados: self.fail("sem fallback"))
        aprovado = atualizar.call_args_list[0].kwargs
        pendente = atualizar.call_args_list[1].kwargs
        self.assertIn("data_pagamento", aprovado)
        self.assertNotIn("data_pagamento", pendente)

    def test_plano_cria_com_slug_unico_e_valor_decimal(self):
        from decimal import Decimal

        manager = MagicMock()
        manager.using.return_value.filter.return_value.exists.side_effect = [
            True, False]
        manager.using.return_value.create.return_value = SimpleNamespace(
            id=3)
        with self._orm_ligado(), \
                patch.object(escritas_orm.PlanoEspelho,
                             "objects", manager):
            resultado = escritas_orm.salvar_plano(
                {"nome": "Premium", "valor_mensal": 350.0,
                 "matricula": 50.0},
                None, lambda dados: self.fail("sem fallback"))
        self.assertEqual(resultado, 3)
        campos = manager.using.return_value.create.call_args.kwargs
        self.assertEqual(campos["slug"], "premium-2")
        self.assertEqual(campos["duracao_meses"], 1)
        self.assertEqual(campos["valor_mensal"], Decimal("350.0"))

    def test_notificacoes_bulk_e_marcar_lidas_so_do_destinatario(self):
        manager = MagicMock()
        linhas = [{
            "destinatario_papel": "admin", "destinatario_codigo": None,
            "tipo": "pagamento_aprovado", "titulo": "Pagamento",
            "mensagem": "Mensalidade aprovada.",
        }]
        with self._orm_ligado(), \
                patch.object(escritas_orm.NotificacaoEspelho,
                             "objects", manager):
            total = escritas_orm.gravar_notificacoes(
                linhas, lambda dados: self.fail("sem fallback"))
            escritas_orm.marcar_notificacoes_lidas(
                "instrutor", 2, [10, 11],
                lambda: self.fail("sem fallback"))
        self.assertEqual(total, 1)
        criadas = manager.using.return_value.bulk_create.call_args.args[0]
        self.assertEqual(criadas[0].destinatario_papel, "admin")
        self.assertIsNone(criadas[0].destinatario_codigo)
        self.assertIsNotNone(criadas[0].criado_em)
        filtro = manager.using.return_value.filter.call_args_list[-1]
        self.assertEqual(
            filtro.kwargs,
            {"destinatario_papel": "instrutor", "lida": False})

    def test_auth_cria_sem_coluna_extra_e_senha_atualiza(self):
        manager = MagicMock()
        manager.using.return_value.create.return_value = SimpleNamespace(
            id=4)
        modelo = MagicMock()
        modelo.objects = manager
        dados = {
            "username": "maria", "email": "maria@example.com",
            "password": "hash", "is_superuser": False,
            "is_staff": False, "is_active": True,
            "first_name": "", "last_name": "",
            "date_joined": "2026-12-22T19:00:00",
        }
        with self._orm_ligado(), \
                patch.object(escritas_contas, "get_user_model",
                             return_value=modelo):
            resultado = escritas_orm.criar_usuario(
                dados, lambda dados_supabase: self.fail("sem fallback"))
            escritas_orm.atualizar_senha_usuario(
                4, "hash-forte", lambda: self.fail("sem fallback"))
        self.assertEqual(resultado, 4)
        campos = manager.using.return_value.create.call_args.kwargs
        self.assertNotIn("possui_pagamento", campos)
        self.assertIsNotNone(campos["date_joined"].tzinfo)
        manager.using.return_value.filter.assert_called_with(id=4)

    def test_cancelar_pix_proprio_atualiza_status_pela_camada_orm(self):
        sdk = MagicMock()
        sdk.payment.return_value.update.return_value = {
            "response": {"status": "cancelled"}}
        with patch.object(base, "sdk", sdk), \
                patch.object(
                    views.escritas_orm, "atualizar_status_pagamento"
                ) as atualizar:
            ok, status = views._cancelar_pix_local(
                {"mp_payment_id": "999", "aluno": 5})
        self.assertTrue(ok)
        self.assertEqual(status, "cancelled")
        self.assertEqual(atualizar.call_args.args[:2], ("999", "cancelled"))



class EscritasCompartilhadasOrmTests(SimpleTestCase):
    """Fase 1: aluno/instrutor/treino/exercicio/avaliacao pelo ORM."""

    def _orm_ligado(self):
        return patch.multiple(
            escritas_base,
            orm_configurado=lambda: True,
            _conexao_disponivel=lambda: True,
            coluna_tenant_existe=lambda: True,
        )

    def test_criar_aluno_orm_status_texto_e_nasce_sem_login(self):
        alunos = MagicMock()
        alunos.using.return_value.filter.return_value.exists.return_value = False
        alunos.using.return_value.create.return_value = SimpleNamespace(
            cod_aluno=5)
        instrutores = MagicMock()
        instrutores.using.return_value.filter.return_value.exists.return_value = False
        auth = MagicMock()
        auth.using.return_value.filter.return_value.values.return_value = [
            {"id": 9}]
        modelo_auth = MagicMock()
        modelo_auth.objects = auth
        with self._orm_ligado(), \
                patch.object(escritas_orm.AlunoEspelho, "objects", alunos), \
                patch.object(escritas_orm.InstrutorEspelho, "objects",
                             instrutores), \
                patch.object(escritas_academia, "get_user_model",
                             return_value=modelo_auth):
            resultado = escritas_orm.criar_aluno({
                "nome": "Aluno", "documento": "123", "email": "a@x.com",
                "Cod_instrutor": "2", "Cod_plano": "1", "status": True,
            }, lambda dados: self.fail("sem fallback"))
        self.assertEqual(resultado, 5)
        campos = alunos.using.return_value.create.call_args.kwargs
        self.assertEqual(campos["cod_instrutor_id"], 2)
        self.assertEqual(campos["cod_plano_id"], 1)
        # Coluna varchar no DDL: formato unico 'true'/'false'.
        self.assertEqual(campos["status"], "true")
        # B02: mesmo existindo conta com o e-mail, aluno nasce sem
        # login; vinculo so no aceite do convite.
        self.assertIsNone(campos["id_auth"])

    def test_sem_orm_criar_aluno_fallback_normalizado_sem_inventar_login(self):
        recebidos = []
        escritas_orm.criar_aluno({
            "nome": "Aluno", "documento": "", "email": "a@x.com",
            "Cod_instrutor": "2", "status": False,
        }, lambda dados: recebidos.append(dados))
        self.assertEqual(recebidos[0]["status"], "false")
        self.assertIsNone(recebidos[0]["documento"])
        self.assertNotIn("ID_auth", recebidos[0])

    def test_edicao_ignora_id_auth_do_formulario(self):
        # B02: nem cadastro nem edicao vinculam login por e-mail ou
        # por ID_auth digitado; so o aceite do convite vincula.
        recebidos = []
        escritas_orm.atualizar_aluno(
            5, {"nome": "Aluno", "email": "a@x.com", "ID_auth": 9},
            lambda dados: recebidos.append(dados))
        self.assertNotIn("ID_auth", recebidos[0])
        recebidos = []
        escritas_orm.atualizar_instrutor(
            2, {"nome": "Instrutor", "email": "i@x.com",
                "ID_auth": 9},
            lambda dados: recebidos.append(dados))
        self.assertNotIn("ID_auth", recebidos[0])
        recebidos = []
        escritas_orm.criar_instrutor(
            {"nome": "Instrutor", "email": "i@x.com", "ID_auth": 9},
            lambda dados: recebidos.append(dados))
        self.assertNotIn("ID_auth", recebidos[0])

    def test_criar_instrutor_campo_opcional_vazio_nao_vira_none(self):
        manager = MagicMock()
        manager.using.return_value.create.return_value = SimpleNamespace(
            cod_instrutor=2)
        with self._orm_ligado(), \
                patch.object(escritas_orm.InstrutorEspelho, "objects",
                             manager):
            resultado = escritas_orm.criar_instrutor({
                "nome": "Instrutor", "num_confef": None,
                "telefone": "", "funcao": "Musculação", "email": None,
            }, lambda dados: self.fail("sem fallback"))
        self.assertEqual(resultado, 2)
        campos = manager.using.return_value.create.call_args.kwargs
        # NOT NULL no DDL, opcional no formulario: texto vazio.
        self.assertEqual(campos["num_confef"], "")
        self.assertEqual(campos["telefone"], "")
        self.assertIsNone(campos["id_auth_id"])

    def test_edicao_vazia_nao_apaga_e_mapeia_fks_e_status(self):
        alunos = MagicMock()
        instrutores = MagicMock()
        with self._orm_ligado(), \
                patch.object(escritas_orm.AlunoEspelho, "objects", alunos), \
                patch.object(escritas_orm.InstrutorEspelho, "objects",
                             instrutores):
            escritas_orm.atualizar_aluno(5, {
                "nome": "Aluno", "email": "", "telefone": None,
                "Cod_instrutor": "3", "status": False,
            }, lambda dados: self.fail("sem fallback"))
            escritas_orm.atualizar_instrutor(2, {
                "nome": "Instrutor", "email": "", "status": False,
            }, lambda dados: self.fail("sem fallback"))
        campos_aluno = (
            alunos.using.return_value.filter.return_value.update
            .call_args.kwargs)
        self.assertEqual(campos_aluno, {
            "nome": "Aluno", "cod_instrutor_id": 3, "status": "false"})
        campos_instrutor = (
            instrutores.using.return_value.filter.return_value.update
            .call_args.kwargs)
        self.assertEqual(
            campos_instrutor, {"nome": "Instrutor", "status": False})

    def test_edicao_idempotente_que_falha_cai_para_caminho_anterior(self):
        manager = MagicMock()
        manager.using.return_value.filter.return_value.update.side_effect = (
            OperationalError("banco fora"))
        recebidos = []
        with self._orm_ligado(), \
                patch.object(escritas_orm.AlunoEspelho, "objects", manager), \
                self.assertLogs("aluno.dominios.core.escritas_orm.base", level="WARNING"):
            escritas_orm.atualizar_aluno(
                5, {"nome": "Aluno", "status": True},
                lambda dados: recebidos.append(dados))
        self.assertEqual(recebidos[0]["status"], "true")

    def test_excluir_com_vinculo_inativa_sem_apagar_historico(self):
        from django.db import IntegrityError

        manager = MagicMock()
        filtro = manager.using.return_value.filter.return_value
        filtro.delete.side_effect = IntegrityError("fk")
        with self._orm_ligado(), \
                patch.object(escritas_orm.AlunoEspelho, "objects", manager):
            modo = escritas_orm.excluir_ou_inativar(
                "aluno", 5, lambda: self.fail("sem fallback"))
        self.assertEqual(modo, "inativado")
        filtro.update.assert_called_once_with(status="false")

    def test_criar_treino_pk_da_sequence_e_falha_ambigua_nao_repete(self):
        manager = MagicMock()
        manager.using.return_value.create.return_value = SimpleNamespace(
            cod_treino=77)
        dados = {
            "cod_treino": 123, "tipo_treino": "Peito", "cod_aluno": 5,
            "cod_instrutor": 2, "data_inicio": "2026-12-22",
            "dia_semana": "terca",
        }
        with self._orm_ligado(), \
                patch.object(escritas_orm.TreinoEspelho, "objects", manager):
            self.assertEqual(
                escritas_orm.criar_treino(
                    dados, lambda d: self.fail("sem fallback")), 77)
        campos = manager.using.return_value.create.call_args.kwargs
        self.assertNotIn("cod_treino", campos)
        self.assertFalse(campos["conclusao"])
        self.assertIsNotNone(campos["criado_em"].tzinfo)

        manager.using.return_value.create.side_effect = OperationalError(
            "falha ambigua")
        fallback = MagicMock()
        with self._orm_ligado(), \
                patch.object(escritas_orm.TreinoEspelho, "objects", manager), \
                self.assertLogs("aluno.dominios.core.escritas_orm.base", level="WARNING"):
            with self.assertRaises(OperationalError):
                escritas_orm.criar_treino(dados, fallback)
        fallback.assert_not_called()

    def test_exercicios_em_lote_e_avaliacao_decimal_meta_vazia(self):
        from decimal import Decimal

        exercicios = MagicMock()
        avaliacoes = MagicMock()
        avaliacoes.using.return_value.create.return_value = (
            SimpleNamespace(id=3))
        with self._orm_ligado(), \
                patch.object(escritas_orm.ExercicioEspelho, "objects",
                             exercicios), \
                patch.object(escritas_orm.AvaliacaoFisicaEspelho, "objects",
                             avaliacoes):
            total = escritas_orm.criar_exercicios([{
                "cod_treino": 10, "exercicio": "Supino", "serie": 4,
                "repeticao": 10, "intervalo": "60s", "carga": 20,
            }], lambda itens: self.fail("sem fallback"))
            resultado = escritas_orm.salvar_avaliacao({
                "cod_aluno": 5, "cod_instrutor": 2,
                "data_avaliacao": "2026-12-22", "peso": 80.5,
                "altura": 1.75, "imc": 26.29, "meta": None,
                "observacoes": "",
            }, lambda dados: self.fail("sem fallback"))
        self.assertEqual(total, 1)
        criados = (
            exercicios.using.return_value.bulk_create.call_args.args[0])
        self.assertEqual(criados[0].cod_treino_id, 10)
        self.assertFalse(criados[0].concluido)
        self.assertEqual(resultado, 3)
        campos = avaliacoes.using.return_value.create.call_args.kwargs
        self.assertEqual(campos["peso"], Decimal("80.5"))
        self.assertIsNone(campos["meta"])
        self.assertEqual(campos["cod_instrutor_id"], 2)

    def test_marcar_exercicio_e_sincronizar_no_escopo_do_aluno(self):
        exercicios = MagicMock()
        treinos = MagicMock()
        with self._orm_ligado(), \
                patch.object(escritas_orm.ExercicioEspelho, "objects",
                             exercicios), \
                patch.object(escritas_orm.TreinoEspelho, "objects", treinos):
            escritas_orm.marcar_exercicio_concluido(
                20, 5, lambda: self.fail("sem fallback"))
            escritas_orm.sincronizar_conclusao_treino(
                10, 5, True, lambda: self.fail("sem fallback"))
        filtro = exercicios.using.return_value.filter.call_args
        self.assertEqual(filtro.kwargs["cod_exercicio"], 20)
        self.assertEqual(filtro.kwargs["cod_treino__cod_aluno_id"], 5)
        atualizar = (
            exercicios.using.return_value.filter.return_value.update)
        atualizar.assert_called_once_with(concluido=True)
        treinos.using.return_value.filter.assert_called_once_with(
            cod_treino=10, cod_aluno_id=5)

    def test_aluno_nao_marca_exercicio_de_outro_aluno(self):
        sessao(self.client, "aluno", cod_aluno=5)
        with patch.object(base, "_linha", side_effect=[
                {"cod_exercicio": 20, "cod_treino": 10,
                 "concluido": False},
                {"cod_treino": 10, "cod_aluno": 6}]), \
                patch.object(views.escritas_orm,
                             "marcar_exercicio_concluido") as marcar:
            resposta = self.client.post(
                "/atualizar/exercicio/5/20/", {"status": "on"})
        self.assertEqual(resposta.status_code, 403)
        marcar.assert_not_called()

    def test_instrutor_cria_treino_pela_camada_orm(self):
        sessao(self.client, "instrutor", cod_instrutor=2)
        with patch.object(base, "aluno_do_instrutor", return_value=True), \
                patch.object(views.escritas_orm, "criar_treino",
                             return_value=77) as criar, \
                patch.object(base, "_notificar"):
            resposta = self.client.post(
                "/adicionar-treino/",
                data=json.dumps({
                    "cod_aluno": 5, "tipo_treino": "Peito",
                    "dia_semana": "terca", "data_inicio": "2026-12-22",
                    "data_final": "2027-01-22",
                }), content_type="application/json")
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()["cod_treino"], 77)
        self.assertEqual(criar.call_args.args[0]["cod_instrutor"], 2)

    def test_admin_cadastra_aluno_e_notifica_com_codigo(self):
        sessao(self.client, "admin")
        with patch.object(views.escritas_orm, "criar_aluno",
                          return_value=5), \
                patch.object(base, "_linha",
                             return_value={"cod_instrutor": 2}), \
                patch.object(base, "_notificar") as notificar:
            resposta = self.client.post("/cadastrar-aluno/", {
                "nome": "Aluno", "cpf": "123", "email": "a@x.com",
                "telefone": "999", "Cod_instrutor": "2",
                "status": "Ativo", "data_nascimento": "2000-01-01",
                "sexo": "Outro", "plano": "1",
            })
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(notificar.call_args.args[-1], 5)

    def test_lista_de_exercicios_invalida_nao_grava_nada(self):
        sessao(self.client, "instrutor", cod_instrutor=2)
        with patch.object(base, "treino_do_instrutor",
                          return_value=True), \
                patch.object(views.escritas_orm,
                             "criar_exercicios") as criar:
            resposta = self.client.post(
                "/adicionar-exercicios/",
                data=json.dumps({"exercicios": [
                    {"cod_treino": 10, "exercicio": "Supino",
                     "serie": 4, "repeticao": 10, "intervalo": "60s"},
                    {"cod_treino": 10, "exercicio": "Crucifixo",
                     "repeticao": 12, "intervalo": "60s"},
                ]}), content_type="application/json")
        self.assertEqual(resposta.status_code, 400)
        criar.assert_not_called()


class MigrationsBaselineTests(SimpleTestCase):
    """Fase 1: baseline de migrations sem DDL no banco existente."""

    # sqlmigrate/makemigrations consultam o recorder de migrations;
    # o banco de teste e o SQLite em memoria dos test_settings,
    # nunca o PostgreSQL real (alias erp removido nos testes).
    databases = {"default"}

    def _migration(self):
        import importlib

        return importlib.import_module(
            "aluno.migrations.0001_baseline_fase1").Migration

    def test_baseline_e_initial_so_com_models_managed_false(self):
        migration = self._migration()
        self.assertTrue(migration.initial)
        nomes = set()
        for operacao in migration.operations:
            self.assertEqual(operacao.__class__.__name__, "CreateModel")
            self.assertFalse(operacao.options.get("managed", True),
                             operacao.name)
            nomes.add(operacao.name)
        self.assertEqual(nomes, {
            "AlunoEspelho", "Aula", "AulaExperimentalEspelho",
            "AvaliacaoFisicaEspelho", "ExercicioEspelho",
            "InstrutorEspelho", "NotificacaoEspelho",
            "PagamentoEspelho", "PlanoEspelho", "ProdutoAdmin",
            "TreinoEspelho",
        })

    def test_sqlmigrate_da_baseline_nao_emite_ddl(self):
        from io import StringIO

        from django.core.management import call_command

        saida = StringIO()
        call_command("sqlmigrate", "aluno", "0001", stdout=saida)
        sql = saida.getvalue().upper()
        for proibido in ("CREATE TABLE", "ALTER TABLE", "DROP TABLE",
                         "CREATE INDEX", "ADD COLUMN"):
            self.assertNotIn(proibido, sql)
        self.assertIn("(NO-OP)", sql)

    def test_makemigrations_check_sem_mudancas_pendentes(self):
        from io import StringIO

        from django.core.management import call_command

        saida = StringIO()
        call_command("makemigrations", check=True, dry_run=True,
                     stdout=saida)
        self.assertIn("No changes detected", saida.getvalue())

    def test_models_legados_sem_tabela_sao_managed_false(self):
        from aluno.models import Aula, ProdutoAdmin

        self.assertFalse(Aula._meta.managed)
        self.assertEqual(Aula._meta.db_table, "aluno_aula")
        self.assertFalse(ProdutoAdmin._meta.managed)
        self.assertEqual(ProdutoAdmin._meta.db_table,
                         "aluno_produtoadmin")


class PlataformaRouterTests(SimpleTestCase):
    """Router: plataforma no alias erp, nunca tabela nova no SQLite."""

    databases = {"default"}

    def _router(self):
        from erpway.database_router import PlataformaRouter

        return PlataformaRouter()

    def test_leitura_escrita_e_migrate_so_no_alias_erp(self):
        from aluno.models_plataforma import Academia, ConviteAcademia

        router = self._router()
        bancos = {
            "default": {"ENGINE": "django.db.backends.sqlite3"},
            "erp": {"ENGINE": "django.db.backends.postgresql"},
        }
        with override_settings(DATABASES=bancos):
            self.assertEqual(router.db_for_read(Academia), "erp")
            self.assertEqual(router.db_for_write(ConviteAcademia), "erp")
        self.assertFalse(router.allow_migrate(
            "default", "aluno", "academia"))
        self.assertTrue(router.allow_migrate("erp", "aluno", "academia"))
        self.assertTrue(router.allow_migrate(
            "erp", "aluno", "auditoria" + "plataforma"))

    def test_sem_alias_erp_nao_inventa_destino_nem_libera_sqlite(self):
        from aluno.models_plataforma import Academia

        router = self._router()
        with override_settings(DATABASES={
                "default": {"ENGINE": "django.db.backends.sqlite3"}}):
            self.assertIsNone(router.db_for_read(Academia))
            self.assertIsNone(router.db_for_write(Academia))
        self.assertFalse(router.allow_migrate(
            "default", "aluno", "conviteacademia"))

    def test_demais_apps_e_espelhos_nao_sao_bloqueados(self):
        from aluno.models_espelho import AlunoEspelho
        from django.contrib.auth.models import User

        router = self._router()
        # auth/django precisam poder registrar as internas no erp;
        # espelho segue explicito nas camadas, sem o router decidir.
        self.assertIsNone(router.allow_migrate("erp", "auth", "user"))
        self.assertIsNone(router.allow_migrate("default", "auth", "user"))
        self.assertIsNone(router.db_for_read(AlunoEspelho))
        self.assertIsNone(router.db_for_read(User))

    def test_migration_0002_so_cria_tabelas_novas_da_plataforma(self):
        import importlib
        from io import StringIO

        from django.core.management import call_command

        migration = importlib.import_module(
            "aluno.migrations.0002_plataforma_router_models").Migration
        nomes = {operacao.name for operacao in migration.operations}
        self.assertEqual(nomes, {
            "Academia", "AuditoriaPlataforma", "ConfiguracaoAcademia",
            "ConviteAcademia", "ModuloAcademia",
        })
        for operacao in migration.operations:
            self.assertEqual(operacao.__class__.__name__, "CreateModel")
            self.assertTrue(operacao.options.get("managed", True))

        saida = StringIO()
        call_command("sqlmigrate", "aluno", "0002", stdout=saida)
        sql = saida.getvalue().upper()
        for tabela in ("PLATAFORMA_ACADEMIA",
                       "PLATAFORMA_CONFIGURACAO_ACADEMIA",
                       "PLATAFORMA_MODULO_ACADEMIA",
                       "PLATAFORMA_CONVITE_ACADEMIA",
                       "PLATAFORMA_AUDITORIA"):
            self.assertIn(f'CREATE TABLE "{tabela}"', sql)
        for proibido in ("ALTER TABLE", "DROP TABLE", "ADD COLUMN"):
            self.assertNotIn(proibido, sql)

class PlataformaModelsTests(TestCase):
    """Models da plataforma no SQLite efemero dos testes."""

    databases = {"default"}

    def setUp(self):
        from django.contrib.auth.models import User

        from aluno.models_plataforma import Academia

        self.dono = User.objects.create_user("dono-plataforma")
        self.academia_a = Academia.objects.create(
            nome="Academia A", slug="academia-a",
            email_responsavel="Responsavel@A.com", criada_por=self.dono)
        self.academia_b = Academia.objects.create(
            nome="Academia B", slug="academia-b",
            email_responsavel="responsavel@b.com", criada_por=self.dono)

    def test_academia_nasce_trial_com_padroes_da_plataforma(self):
        self.assertEqual(self.academia_a.status, "trial")
        self.assertTrue(self.academia_a.operante)
        self.assertEqual(self.academia_a.email_responsavel,
                         "responsavel@a.com")
        config = self.academia_a.configuracao_efetiva()
        self.assertEqual(config["vencimento"], "aniversario_matricula")
        self.assertEqual(config["cadastro"], "convite")
        self.assertTrue(self.academia_a.modulo_ativo("pix_manual"))
        self.assertFalse(self.academia_a.modulo_ativo("pix_automatico"))
        self.assertFalse(self.academia_a.modulo_ativo("cartao_recorrente"))

    def test_configuracao_e_flag_valem_so_para_a_propria_academia(self):
        from aluno.models_plataforma import (
            ConfiguracaoAcademia, ModuloAcademia)

        ConfiguracaoAcademia.objects.create(
            academia=self.academia_a, vencimento="dia_fixo",
            vencimento_dia_fixo=10, tolerancia_atraso_dias=3)
        ModuloAcademia.objects.create(
            academia=self.academia_a, modulo="cartao_recorrente",
            ativo=True, atualizado_por=self.dono)

        self.assertEqual(
            self.academia_a.configuracao_efetiva()["vencimento"],
            "dia_fixo")
        self.assertTrue(self.academia_a.modulo_ativo("cartao_recorrente"))
        # A outra academia nao herda nada: isolamento por academia_id.
        self.assertEqual(
            self.academia_b.configuracao_efetiva()["vencimento"],
            "aniversario_matricula")
        self.assertFalse(self.academia_b.modulo_ativo("cartao_recorrente"))
        self.assertEqual(
            list(ModuloAcademia.objects.da_academia(
                self.academia_b.id)), [])
        self.assertEqual(
            ModuloAcademia.objects.da_academia(
                self.academia_a.id).count(), 1)
        self.assertEqual(
            list(ModuloAcademia.objects.da_academia(None)), [])

    def test_configuracao_dia_fixo_sem_dia_e_recusada_pelo_banco(self):
        from django.db import IntegrityError, transaction

        from aluno.models_plataforma import ConfiguracaoAcademia

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ConfiguracaoAcademia.objects.create(
                    academia=self.academia_a, vencimento="dia_fixo")

    def test_convite_guarda_so_hash_e_aceite_e_uso_unico(self):
        from aluno.models_plataforma import ConviteAcademia

        convite, token = ConviteAcademia.emitir(
            self.academia_a, "Novo@A.com", papel="owner",
            criado_por=self.dono)
        self.assertNotEqual(convite.token_hash, token)
        self.assertEqual(len(convite.token_hash), 64)
        self.assertEqual(convite.email, "novo@a.com")
        self.assertIsNone(ConviteAcademia.por_token("token-errado"))
        achado = ConviteAcademia.por_token(token)
        self.assertEqual(achado.id, convite.id)
        self.assertTrue(achado.esta_valido())

        achado.aceitar(self.dono)
        self.assertEqual(achado.status, "aceito")
        self.assertFalse(achado.esta_valido())
        with self.assertRaises(ValueError):
            achado.aceitar(self.dono)

    def test_convite_pendente_duplicado_e_expirado(self):
        from datetime import timedelta

        from django.db import IntegrityError, transaction
        from django.utils import timezone

        from aluno.models_plataforma import ConviteAcademia

        convite, _token = ConviteAcademia.emitir(
            self.academia_a, "dup@a.com", papel="admin")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ConviteAcademia.emitir(
                    self.academia_a, "dup@a.com", papel="admin")
        # Mesmo e-mail em outra academia e outro tenant: permitido.
        outro, _ = ConviteAcademia.emitir(
            self.academia_b, "dup@a.com", papel="admin")
        self.assertNotEqual(outro.academia_id, convite.academia_id)

        convite.expira_em = timezone.now() - timedelta(minutes=1)
        self.assertFalse(convite.esta_valido())

    def test_auditoria_registra_e_nao_pode_ser_alterada(self):
        from aluno.models_plataforma import AuditoriaPlataforma

        registro = AuditoriaPlataforma.registrar(
            "academia.modulo_ativado", academia=self.academia_a,
            ator=self.dono, entidade="modulo",
            entidade_id="cartao_recorrente",
            detalhes={"ativo": True})
        self.assertEqual(registro.ator_rotulo, "dono-plataforma")
        self.assertEqual(
            AuditoriaPlataforma.objects.da_academia(
                self.academia_a.id).count(), 1)
        self.assertEqual(
            AuditoriaPlataforma.objects.da_academia(
                self.academia_b.id).count(), 0)
        registro.acao = "outra"
        with self.assertRaises(ValueError):
            registro.save()
        with self.assertRaises(ValueError):
            registro.delete()


class PrepararMigrationsFase1Tests(SimpleTestCase):
    """Pre-checagem somente leitura da aplicacao das migrations."""

    def _base(self):
        from aluno.management.commands.preparar_migrations_fase1 import (
            COLUNAS_INTERNAS_ATUAIS, TABELAS_INTERNAS, TABELAS_VIVAS)

        tabelas = set(TABELAS_VIVAS) | set(TABELAS_INTERNAS)
        colunas = {}
        for (tabela, coluna), tamanho in COLUNAS_INTERNAS_ATUAIS.items():
            colunas.setdefault(tabela, {})[coluna] = tamanho
        internas = {
            ("admin", "0001_initial"), ("auth", "0001_initial"),
            ("contenttypes", "0001_initial"),
            ("contenttypes", "0002_remove_content_type_name"),
            ("sessions", "0001_initial"),
        }
        return tabelas, colunas, internas

    def _classificar(self, registros, tabelas, colunas, internas):
        from aluno.management.commands.preparar_migrations_fase1 import (
            classificar)

        return classificar(registros, tabelas, colunas, internas)

    def test_internas_completas_libera_so_o_app_aluno(self):
        tabelas, colunas, internas = self._base()
        cenario, motivos = self._classificar(
            set(internas), tabelas, colunas, internas)
        self.assertEqual(cenario, "pronto_aluno")
        self.assertEqual(motivos, [])

    def test_sem_registros_libera_registrar_internas_antes(self):
        tabelas, colunas, internas = self._base()
        cenario, _ = self._classificar(set(), tabelas, colunas, internas)
        self.assertEqual(cenario, "pronto_registrar_internas")

    def test_registros_parciais_mandam_parar(self):
        # So as iniciais registradas: --fake-initial executaria as
        # internas seguintes sobre o schema atual e quebraria no meio.
        tabelas, colunas, internas = self._base()
        registros = {c for c in internas if c[1] == "0001_initial"}
        cenario, motivos = self._classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "parar")
        self.assertTrue(any("parciais" in m for m in motivos))

    def test_schema_interno_antigo_manda_parar(self):
        tabelas, colunas, internas = self._base()
        colunas["django_content_type"]["name"] = 100
        cenario, motivos = self._classificar(
            set(), tabelas, colunas, internas)
        self.assertEqual(cenario, "parar")
        self.assertTrue(any("coluna name" in m for m in motivos))

    def test_plataforma_pela_metade_manda_parar(self):
        tabelas, colunas, internas = self._base()
        tabelas.add("plataforma_academia")
        cenario, _ = self._classificar(
            set(internas), tabelas, colunas, internas)
        self.assertEqual(cenario, "parar")

    def test_tudo_aplicado_e_ja_aplicadas(self):
        from aluno.management.commands.preparar_migrations_fase1 import (
            COLUNAS_0003, MIGRATIONS_ALUNO, TABELAS_DOMINIO_TENANT,
            TABELAS_PLATAFORMA)

        tabelas, colunas, internas = self._base()
        tabelas |= set(TABELAS_PLATAFORMA)
        for tabela, nomes in COLUNAS_0003.items():
            colunas[tabela] = {nome: None for nome in nomes}
        for tabela in TABELAS_DOMINIO_TENANT:
            colunas.setdefault(tabela, {})["academia_id"] = None
        colunas.setdefault(
            "plataforma_convite_primeiro_acesso", {}
        )["academia_id"] = None
        colunas.setdefault("instrutor", {})["sobrenome"] = None
        colunas.setdefault(
            "avaliacao_fisica", {})["validade_ate"] = None
        colunas.setdefault(
            "aulas_experimentais", {})["cod_aluno_convertido"] = None
        colunas.setdefault("plataforma_imagem", {})["dados"] = None
        colunas.setdefault(
            "plataforma_dois_fatores_dono", {}
        )["ultimo_passo_totp"] = None
        colunas.setdefault(
            "plataforma_dispositivo_confiavel", {}
        )["familia_hash"] = None
        colunas.setdefault(
            "plataforma_gateway_academia", {}
        )["oauth_refresh_token_cifrado"] = None
        colunas.setdefault(
            "plataforma_aparelho_push", {})["token"] = None
        colunas.setdefault("aluno", {})["dia_vencimento"] = None
        colunas.setdefault(
            "plataforma_acesso_academia", {}
        )["chave_conector_hash"] = None
        colunas.setdefault(
            "plataforma_registro_acesso", {})["liberado"] = None
        registros = set(internas) | {
            ("aluno", nome) for nome in MIGRATIONS_ALUNO}
        cenario, motivos = self._classificar(
            registros, tabelas, colunas, internas)
        self.assertEqual(cenario, "ja_aplicadas")
        self.assertEqual(motivos, [])

    def test_sem_alias_erp_falha_sem_gravar(self):
        from io import StringIO

        from django.core.management import call_command
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("preparar_migrations_fase1", stdout=StringIO())
