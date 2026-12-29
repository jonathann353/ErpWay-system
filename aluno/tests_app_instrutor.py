"""App do instrutor: papel, isolamento e sem financeiro.

Instrutor entra com a mesma conta do web, so ve os alunos
dele, sem documento/CPF/mensalidade em nenhum payload, sem
impersonacao. Token de aluno nao abre rota de instrutor e
vice-versa. Avaliacao mantem altura fixa da primeira.
"""

import json
from unittest.mock import patch

from django.urls import reverse

from aluno.dominios.core import base
from aluno.models_espelho import TreinoEspelho

from .tests_app_api import AppApiBase


class AppInstrutorBase(AppApiBase):
    def login_instrutor(self):
        with patch.object(base, "supabase", self.fake()):
            resposta = self.post_json("app_login", {
                "username": "igor-app",
                "password": "senha-forte-1",
                "dispositivo": "Celular de teste",
            })
        self.assertEqual(resposta.status_code, 200, resposta.content)
        return resposta.json()


class AppInstrutorLoginTests(AppInstrutorBase):
    def test_instrutor_entra_com_papel_instrutor(self):
        dados = self.login_instrutor()
        self.assertEqual(dados["papel"], "instrutor")
        self.assertEqual(
            dados["usuario"]["cod_instrutor"],
            self.dados["a"]["instrutor"].cod_instrutor)
        self.assertTrue(dados["access_token"])

    def test_token_aluno_nao_abre_instrutor_e_vice_versa(self):
        aluno = self.login()
        instrutor = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            self.assertEqual(
                self.get_token(
                    "app_instrutor_inicio",
                    aluno["access_token"]).status_code, 403)
            self.assertEqual(
                self.get_token(
                    "app_inicio",
                    instrutor["access_token"]).status_code, 403)
            self.assertEqual(
                self.get_token(
                    "app_instrutor_eu",
                    instrutor["access_token"]).status_code, 200)

    def test_refresh_instrutor_mantem_papel(self):
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            rotacao = self.post_json("app_refresh", {
                "refresh_token": par["refresh_token"]})
        self.assertEqual(rotacao.status_code, 200, rotacao.content)
        self.assertEqual(rotacao.json()["papel"], "instrutor")


class AppInstrutorDadosTests(AppInstrutorBase):
    def test_inicio_so_alunos_dele_sem_documento_nem_financeiro(self):
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.get_token(
                "app_instrutor_inicio", par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        dados = resposta.json()
        codigos = [a["cod_aluno"] for a in dados["alunos"]]
        self.assertIn(self.aluno_a.cod_aluno, codigos)
        self.assertNotIn(
            self.dados["b"]["aluno"].cod_aluno, codigos)
        texto = json.dumps(dados).lower()
        for proibido in ("documento", "cpf", "mensalidade",
                         "pagamento", "valor_mensal", "12345678901"):
            self.assertNotIn(proibido, texto)
        # Base da avaliacao: altura/meta da primeira avaliacao.
        aluno = next(a for a in dados["alunos"]
                     if a["cod_aluno"] == self.aluno_a.cod_aluno)
        self.assertEqual(
            float(aluno["avaliacao_base"]["altura"]), 1.70)

    def test_aluno_de_outro_instrutor_404(self):
        par = self.login_instrutor()
        outro = self.dados["b"]["aluno"].cod_aluno
        with patch.object(base, "supabase", self.fake()):
            resposta = self.client.get(
                reverse("app_instrutor_aluno", args=[outro]),
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
        self.assertEqual(resposta.status_code, 404)

    def test_avaliacao_altura_forjada_ignorada(self):
        from aluno.dominios.treinos import servicos as treinos_svc
        capturado = {}
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    treinos_svc.escritas_orm, "salvar_avaliacao",
                    side_effect=lambda avaliacao, fallback:
                        capturado.update(avaliacao) or 1):
            resposta = self.client.post(
                reverse("app_instrutor_salvar_avaliacao",
                        args=[self.aluno_a.cod_aluno]),
                data=json.dumps({
                    "data_avaliacao": "2026-12-28",
                    "peso": 69, "altura": 1.90, "meta": 67,
                    "observacoes": "Nova meta",
                    "validade_ate": "2027-01-28",
                }),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(float(capturado["altura"]), 1.70)
        self.assertEqual(float(capturado["meta"]), 67)
        self.assertEqual(capturado["observacoes"], "Nova meta")

    def test_montar_treino_com_exercicios(self):
        from types import SimpleNamespace
        from aluno.dominios.app import views_instrutor
        par = self.login_instrutor()
        criado = TreinoEspelho.objects.create(
            tipo_treino="Costas e bíceps",
            cod_aluno_id=self.aluno_a.cod_aluno,
            cod_instrutor_id=self.dados["a"]["instrutor"].cod_instrutor,
            criado_em="2026-12-28T10:00:00Z",
            academia_id=self.academia_a.pk)
        with patch.object(base, "supabase", self.fake()), \
                patch.object(
                    views_instrutor.treinos_servicos,
                    "adicionar_treino",
                    return_value=SimpleNamespace(
                        dados={"cod_treino": criado.cod_treino},
                        mensagem="")) as mock_treino, \
                patch.object(
                    views_instrutor.treinos_servicos,
                    "adicionar_exercicios",
                    return_value=SimpleNamespace(
                        dados={}, mensagem="")) as mock_exercicios:
            resposta = self.client.post(
                reverse("app_instrutor_criar_treino",
                        args=[self.aluno_a.cod_aluno]),
                data=json.dumps({
                    "tipo_treino": "Costas e bíceps",
                    "dia_semana": "Segunda",
                    "data_inicio": "2026-12-28",
                    "data_final": "2027-01-28",
                    "exercicios": [{
                        "nome_exercicio": "Remada curvada com barra",
                        "serie": 4, "repeticoes": 12,
                        "intervalo": "60s", "carga": 14,
                    }],
                }),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(
            resposta.json()["cod_treino"], criado.cod_treino)
        # Servico chamado com o aluno da rota e o instrutor do
        # token; exercicios pendurados no treino criado.
        self.assertEqual(
            mock_treino.call_args.args[1]["cod_aluno"],
            self.aluno_a.cod_aluno)
        itens = mock_exercicios.call_args.args[1]["exercicios"]
        self.assertEqual(itens[0]["cod_treino"], criado.cod_treino)
        self.assertEqual(
            itens[0]["exercicio"], "Remada curvada com barra")


class AppInstrutorCompletarTests(AppInstrutorBase):
    def test_inicio_traz_status_validade_e_conferencia(self):
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            resposta = self.get_token(
                "app_instrutor_inicio", par["access_token"])
        self.assertEqual(resposta.status_code, 200, resposta.content)
        dados = resposta.json()
        self.assertEqual(
            dados["alunos_status"]["labels"],
            ["Ativos", "Inativos", "Sem status"])
        self.assertEqual(
            sum(dados["alunos_status"]["valores"]),
            len(dados["alunos"]))
        for grupo in ("treinos", "avaliacoes"):
            for estado in ("vencendo", "vencido"):
                self.assertIn(estado, dados["kpi_validade"][grupo])
        for campo in ("total", "aguardando_ok", "divergencia",
                      "pendente", "disponivel"):
            self.assertIn(campo, dados["kpi_conferencia"])
        for grupo in ("treinos", "avaliacoes"):
            tendencia = dados["kpi_validade"][grupo]["tendencia_7d"]
            self.assertIn("vencendo", tendencia)
            self.assertIn("vencido", tendencia)

    def test_meus_dados_e_contato_so_email_telefone(self):
        from aluno.dominios.academia import servicos as academia_svc
        capturado = {}
        par = self.login_instrutor()
        with patch.object(base, "supabase", self.fake()):
            eu = self.get_token(
                "app_instrutor_eu", par["access_token"])
            self.assertEqual(eu.status_code, 200, eu.content)
            instrutor = eu.json()["instrutor"]
            self.assertIn("email", instrutor)
            self.assertIn("telefone", instrutor)
            self.assertNotIn("documento", json.dumps(instrutor).lower())
            with patch.object(
                    academia_svc.escritas_orm, "atualizar_instrutor",
                    side_effect=lambda cod, dados, fallback:
                        capturado.update(dados) or 1):
                resposta = self.client.post(
                    reverse("app_instrutor_eu_contato"),
                    data=json.dumps({
                        "email": "igor.novo@exemplo.com",
                        "telefone": "(51) 99999-0000",
                        "nome": "Nome Forjado",
                        "status": False,
                        "funcao": "Admin",
                        "num_confef": "000000",
                    }),
                    content_type="application/json",
                    HTTP_AUTHORIZATION=f"Bearer {par['access_token']}")
        self.assertEqual(resposta.status_code, 200, resposta.content)
        self.assertEqual(
            capturado,
            {"email": "igor.novo@exemplo.com",
             "telefone": "(51) 99999-0000"})

    def test_telas_instrutor_completas_no_app(self):
        from pathlib import Path
        raiz = Path(__file__).resolve().parent.parent
        tela = (raiz / "app/src/screens/InstrutorScreens.tsx").read_text(
            encoding="utf-8")
        for trecho in (
                "Meus alunos por status", "GraficoPizzaStatus",
                "Treinos vencendo/vencidos",
                "Avaliações vencendo/vencidas",
                "Cadastros aguardando conferência",
                "GradeKpis", "pontinhos", "KpiAgrupado",
                "Ver todos os", "Evolução do aluno",
                "Progresso até a meta", "InstrutorMeusDadosScreen",
                "Trocar foto", "CadastroForm", "Meu cadastro",
                "Todos os treinos", "Buscar exercício deste treino"):
            self.assertIn(trecho, tela)
        # Ficha mostra so os 3 ultimos treinos; Ver todos abre
        # outra tela (sem expandir o card para baixo).
        self.assertIn("treinosOrdenados.slice(0, 3)", tela)
        self.assertIn("Ver todos os ${treinosOrdenados.length} treinos", tela)
        self.assertNotIn("Ver menos", tela)
        self.assertNotIn("expandidos", tela)
        # Card do treino mostra so o primeiro exercicio.
        self.assertIn("treino.exercicios[0]", tela)
