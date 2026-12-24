"""Regressao: editar instrutor gravava e notificava, mas o
servico nao retornava Resultado e a view quebrava em
_traduzir com AttributeError (None.mensagem), sem popup de
sucesso e sem recarregar a informacao na tela do admin.
"""

import ast
import pathlib
from unittest.mock import patch

from django.urls import reverse

from aluno.dominios.academia import servicos as servicos_academia
from aluno.dominios.core import base
from aluno.models_espelho import AlunoEspelho, InstrutorEspelho
from aluno.tests_b01 import DuasAcademiasBase


class EditarInstrutorTests(DuasAcademiasBase):
    def test_editar_instrutor_sucesso_popup_e_reflexo(self):
        instrutor = self.dados["a"]["instrutor"]
        def atualizar(cod, dados, fallback):
            InstrutorEspelho.objects.filter(
                cod_instrutor=cod).update(**dados)
            return 1
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(servicos_academia.escritas_orm,
                             "atualizar_instrutor", atualizar):
            resposta = self.client.post(
                reverse("editar_instrutor",
                        args=[instrutor.cod_instrutor]),
                {"nome": "Igor Editado", "sobrenome": "Almeida",
                 "telefone": "51999990000",
                 "email": instrutor.email, "status": "true"})
            self.assertEqual(resposta.status_code, 302)
            self.assertEqual(resposta.url, reverse("dashboard"))
            painel = self.client.get(reverse("dashboard"))
        instrutor.refresh_from_db()
        self.assertEqual(instrutor.nome, "Igor Editado")
        self.assertEqual(instrutor.telefone, "51999990000")
        self.assertContains(
            painel, "Instrutor atualizado com sucesso!")

    def test_editar_instrutor_sem_nome_erro_sem_gravar(self):
        instrutor = self.dados["a"]["instrutor"]
        nome_antes = instrutor.nome
        def atualizar(cod, dados, fallback):
            InstrutorEspelho.objects.filter(
                cod_instrutor=cod).update(**dados)
            return 1
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(servicos_academia.escritas_orm,
                             "atualizar_instrutor", atualizar):
            resposta = self.client.post(
                reverse("editar_instrutor",
                        args=[instrutor.cod_instrutor]),
                {"nome": ""})
            self.assertEqual(resposta.status_code, 302)
            painel = self.client.get(reverse("dashboard"))
        instrutor.refresh_from_db()
        self.assertEqual(instrutor.nome, nome_antes)
        self.assertContains(
            painel, "Informe o nome do instrutor.")

    def test_editar_aluno_irma_continua_com_resultado(self):
        aluno = self.dados["a"]["aluno"]
        def atualizar(cod, dados, fallback):
            dados = dict(dados)
            if "status" in dados:
                dados["status"] = "true" if dados["status"] else "false"
            AlunoEspelho.objects.filter(
                cod_aluno=cod).update(**dados)
            return 1
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(servicos_academia.escritas_orm,
                             "atualizar_aluno", atualizar):
            resposta = self.client.post(
                reverse("editar_aluno", args=[aluno.cod_aluno]),
                {"nome": "Maria Editada", "status": "true"})
            self.assertEqual(resposta.status_code, 302)
            painel = self.client.get(reverse("dashboard"))
        aluno.refresh_from_db()
        self.assertEqual(aluno.nome, "Maria")
        self.assertEqual(aluno.sobrenome, "Editada")
        self.assertContains(
            painel, "Aluno atualizado com sucesso!")


class ContratoResultadoTests(DuasAcademiasBase):
    """Nenhum servico consumido como Resultado pode cair fora
    da funcao sem retornar: sucesso sem return vira None na
    view e AttributeError depois de ja ter gravado."""

    def test_servicos_consumidos_retornam_resultado(self):
        raiz = pathlib.Path(__file__).resolve().parent
        # Funcoes chamadas nas views com resultado = servicos.X
        # ou _traduzir(request, servicos.X(...)).
        consumidas = set()
        for caminho in raiz.rglob("*.py"):
            if caminho.name.startswith("tests"):
                continue
            arvore = ast.parse(caminho.read_text())
            for no in ast.walk(arvore):
                chamadas = []
                if isinstance(no, ast.Assign) and any(
                        isinstance(alvo, ast.Name)
                        and alvo.id == "resultado"
                        for alvo in no.targets):
                    chamadas.append(no.value)
                if isinstance(no, ast.Call) and isinstance(
                        no.func, ast.Name) and \
                        no.func.id == "_traduzir":
                    chamadas.extend(no.args)
                for chamada in chamadas:
                    if not isinstance(chamada, ast.Call):
                        continue
                    func = chamada.func
                    if isinstance(func, ast.Attribute) and \
                            isinstance(func.value, ast.Name) and \
                            func.value.id.startswith("servicos"):
                        consumidas.add(func.attr)
        self.assertIn("editar_instrutor", consumidas)
        faltando = []
        for caminho in raiz.rglob("servicos*.py"):
            arvore = ast.parse(caminho.read_text())
            for no in ast.walk(arvore):
                if not isinstance(no, ast.FunctionDef):
                    continue
                if no.name not in consumidas:
                    continue
                ultimo = no.body[-1]
                if not isinstance(ultimo, (ast.Return, ast.Raise,
                                           ast.If, ast.Try)):
                    faltando.append(f"{caminho.name}:{no.name}")
                    continue
                if isinstance(ultimo, ast.Try) and not any(
                        isinstance(filho, ast.Return)
                        for filho in ultimo.body):
                    # try/except raise sem return no corpo:
                    # sucesso cai fora e retorna None.
                    faltando.append(f"{caminho.name}:{no.name}")
        self.assertEqual(faltando, [])
