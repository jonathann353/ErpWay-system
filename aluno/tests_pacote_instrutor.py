"""Pacote instrutor: notificacao, privacidade, treinos e nome.

Caso do Jonathan no teste do zero: inativar nao avisou o
instrutor, documento aparecia para o instrutor, Ver todos os
treinos dava erro e o nome virava 'Nome nao disponivel'.
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase

from aluno.dominios.academia import servicos as servicos_academia
from aluno.dominios.academia import servicos_telas
from aluno.dominios.core import base, servicos_notificacoes
from aluno.dominios.core.servicos import ContextoOperacao
from aluno.dominios.treinos import views as treinos_views


class NotificacaoPorDestinatarioTests(SimpleTestCase):
    def test_falha_de_um_destinatario_nao_derruba_o_outro(self):
        gravadas = []

        def gravar(linhas, fallback):
            papel = linhas[0]["destinatario_papel"]
            if papel == "aluno":
                raise RuntimeError("falha simulada")
            gravadas.append(linhas[0])
            return 1

        contexto = ContextoOperacao(
            ator=("admin", None, "Administração"))
        with patch.object(
                servicos_notificacoes.escritas_orm,
                "gravar_notificacoes", gravar):
            total = servicos_notificacoes.gravar(
                contexto, object(),
                [("aluno", 5), ("instrutor", 2)],
                "aluno_inativado",
                {"aluno": "Seu cadastro foi inativado",
                 "instrutor": "Seu aluno foi inativado"},
                {"aluno": "Acesso pausado.",
                 "instrutor": "Lucas foi inativado."},
                "aluno", 5)
        self.assertEqual(total, 1)
        self.assertEqual(
            gravadas[0]["destinatario_papel"], "instrutor")
        self.assertEqual(gravadas[0]["destinatario_codigo"], 2)


class PrivacidadeInstrutorTests(SimpleTestCase):
    def test_post_forjado_so_altera_telefone_e_email(self):
        capturado = {}
        antes = {
            "nome": "Lucas", "sobrenome": "Martins",
            "email": "lucas@exemplo.com", "telefone": "111",
            "documento": "52998224725", "status": "true",
            "Cod_instrutor": 2, "Cod_plano": 1,
        }
        contexto = ContextoOperacao(
            academia=SimpleNamespace(
                pk=1, limite_alunos_ativos=None),
            ator=("instrutor", 2, "Pedro"),
            notificar=lambda *a, **k: None)
        with patch.object(base, "_linha", return_value=antes), \
                patch.object(
                    servicos_academia.escritas_orm,
                    "atualizar_aluno",
                    lambda cod, dados, fallback:
                    capturado.update(dados) or 1):
            servicos_academia.editar_aluno(
                contexto, 5,
                {"nome": "Outro", "sobrenome": "Nome",
                 "cpf": "11144477735", "status": "Inativo",
                 "plano": "99", "Cod_instrutor": "99",
                 "email": "novo@exemplo.com",
                 "telefone": "51999990000"},
                False, False, lambda *a, **k: None)
        self.assertEqual(capturado["email"], "novo@exemplo.com")
        self.assertEqual(capturado["telefone"], "51999990000")
        self.assertEqual(capturado["nome"], "Lucas")
        for proibido in ("documento", "status", "Cod_plano",
                         "Cod_instrutor", "sobrenome"):
            self.assertNotIn(proibido, capturado)

    def test_template_instrutor_sem_documento_e_fetch_certo(self):
        html = Path(
            settings.BASE_DIR, "templates", "instrutor",
            "dashboard.html").read_text(encoding="utf-8")
        self.assertNotIn("cpf", html.lower())
        self.assertNotIn("ultimo_treino", html)
        self.assertIn("treino_validade", html)
        self.assertIn("/api/treinos/aluno/${cod_aluno}/", html)
        self.assertNotIn("/api/treinos/aluno/${cod_aluno}`", html)
        self.assertIn('id="editStatus" type="text"', html)
        self.assertIn("readonly", html)


class TreinosEndpointTests(SimpleTestCase):
    def test_sem_treino_e_com_treino_retornam_json(self):
        factory = RequestFactory()
        for dados in ([], [{"treino": {
                "cod_treino": 1, "tipo_treino": "A",
                "data_final": "2027-01-31", "exercicios": []}}]):
            with patch.object(
                    treinos_views, "pode_ver_aluno",
                    return_value=True), patch.object(
                    treinos_views.servicos, "treinos_do_aluno",
                    return_value=dados):
                resposta = treinos_views.listar_treinos_do_aluno(
                    factory.get("/api/treinos/aluno/5/"), 5)
            self.assertEqual(resposta.status_code, 200)
            self.assertIn(b"treino" if dados else b"[]",
                          resposta.content)


class NomeReservaTests(SimpleTestCase):
    def test_dashboard_usa_nome_da_sessao_se_leitura_falhar(self):
        buscas = {
            "alunos": [], "instrutor": {},
            "treinos": ([], "data_inicio"), "avaliacoes": [],
            "agenda": [], "planos": [],
        }
        extras = {"linhas": {}, "ultimos": {}}
        with patch.object(
                servicos_telas.base, "_paralelo",
                side_effect=[buscas, extras]):
            contexto = servicos_telas.dados_dashboard_instrutor(
                2, nome_reserva="Pedro Renato")
        self.assertEqual(contexto["instrutor_nome"], "Pedro Renato")
