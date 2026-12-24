"""Regressao pre-migration (2026-12-23, maquina do dono).

Antes de aplicar 0005-0009, as tres telas da academia deram 500:
a leitura ORM pedia academia_id (coluna da 0006, ainda
inexistente), caia para o fallback e o carregamento paralelo
reutilizava o mesmo contextvars.Context em varias threads
(RuntimeError: cannot enter context). Estes testes provam o
helper paralelo, a leitura sem as colunas novas, a escrita pelo
caminho legado e as tres telas abrindo sem as migrations.
"""

import time
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from .dominios.core import base, tenant
from .dominios.treinos import servicos as treinos_servicos
from .dominios.core.escritas_orm import base as escritas_base
from .dominios.core.leituras_orm import base as leituras_base
from .models_espelho import AlunoEspelho, PagamentoEspelho


class _Query:
    def __init__(self, data=None):
        self.data = data or []

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def in_(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def range(self, *a, **k):
        return self

    def execute(self):
        return SimpleNamespace(data=self.data)


class _SupabaseLegado:
    """Banco pre-0006: linhas sem academia_id/codigo_origem/lote."""

    def __init__(self):
        self.tabelas = {
            "aluno": [{
                "cod_aluno": 5, "nome": "Aluno Legado",
                "status": "true", "Cod_instrutor": 12,
                "Cod_plano": 1, "email": "aluno@example.com",
            }],
            "instrutor": [{
                "cod_instrutor": 12, "nome": "Instrutor Legado",
                "status": True, "email": "instrutor@example.com",
            }],
            "planos": [{
                "id": 1, "nome": "Mensal", "valor_mensal": 100,
                "slug": "mensal", "duracao_meses": 1,
            }],
        }

    def table(self, nome):
        return _Query(self.tabelas.get(nome, []))


def _sessao(client, papel, **extra):
    session = client.session
    session["user_id"] = 1
    session["username"] = "teste"
    session["papel"] = papel
    session.update(extra)
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key


class ParaleloTests(SimpleTestCase):
    def test_contexto_por_tarefa_com_tenant(self):
        def tarefa():
            time.sleep(0.02)
            return tenant.academia_id()

        with tenant.escopo(7):
            resultado = base._paralelo(
                a=tarefa, b=tarefa, c=tarefa, d=tarefa)
        self.assertEqual(resultado, {"a": 7, "b": 7, "c": 7, "d": 7})

    def test_excecao_de_uma_tarefa_nao_derruba_as_outras(self):
        def quebra():
            raise ValueError("falha simulada")

        resultado = base._paralelo(ok=lambda: 1, ruim=quebra)
        self.assertEqual(resultado["ok"], 1)
        self.assertIsInstance(resultado["ruim"], ValueError)


class LeituraPre0006Tests(SimpleTestCase):
    def test_valores_sem_colunas_da_0006(self):
        with patch.object(leituras_base, "coluna_tenant_existe",
                          return_value=False):
            sql = str(leituras_base._valores(
                AlunoEspelho.objects.all(), AlunoEspelho).query)
            sql_parcial = str(leituras_base._valores(
                PagamentoEspelho.objects.all(), PagamentoEspelho,
                ("id", "valor", "academia_id")).query)
        for coluna in ("academia_id", "codigo_origem",
                       "lote_importacao_id"):
            self.assertNotIn(coluna, sql)
        self.assertNotIn("academia_id", sql_parcial)

    def test_linha_legada_ganha_academia_none(self):
        linha = leituras_base._normalizar_linha(
            {"cod_aluno": 5, "nome": "Legado"}, contexto="aluno")
        self.assertIsNone(linha["academia_id"])


class EscritaPre0006Tests(SimpleTestCase):
    def test_escrita_vai_pelo_fallback_legado(self):
        chamou_orm = []
        with patch.object(escritas_base, "orm_configurado",
                          return_value=True), \
                patch.object(escritas_base, "coluna_tenant_existe",
                             return_value=False):
            resultado = escritas_base._escrever(
                "teste",
                lambda: chamou_orm.append(True),
                lambda: "legado")
        self.assertEqual(resultado, "legado")
        self.assertEqual(chamou_orm, [])

    def test_carimbar_remove_colunas_inexistentes(self):
        dados = {"nome": "X", "academia_id": 7,
                 "codigo_origem": "a", "lote_importacao_id": 3}
        with patch.object(escritas_base, "coluna_tenant_existe",
                          return_value=False):
            resultado = escritas_base._carimbar(dados)
        self.assertEqual(resultado, {"nome": "X"})


class TelasPreMigrationTests(SimpleTestCase):
    def test_tres_telas_abrem_sem_as_migrations(self):
        falso = _SupabaseLegado()
        with patch.object(base, "supabase", falso), \
                patch.object(treinos_servicos, "_catalogo_gifs",
                             return_value=[]):
            _sessao(self.client, "admin")
            self.assertEqual(
                self.client.get("/dashboard/").status_code, 200)
            _sessao(self.client, "instrutor", cod_instrutor=12)
            self.assertEqual(
                self.client.get(
                    "/dashboard_instrutor/12/").status_code, 200)
            _sessao(self.client, "aluno", cod_aluno=5)
            self.assertEqual(
                self.client.get("/perfil/5/").status_code, 200)
