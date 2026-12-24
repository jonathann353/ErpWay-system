"""Sobrenome (aluno/instrutor) e carga do exercicio.

Aluno ja tinha sobrenome no DDL; instrutor ganha na migration
0010 (gerada, nao aplicada): antes dela, sobrenome preenchido e
recusado com aviso e leitura nao seleciona a coluna. Carga em
kg: vazia e None, negativa recusada, instrutor dono edita.
"""

import json
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from aluno.dominios.academia import servicos as servicos_academia
from aluno.dominios.core import base, leituras_orm
from aluno.dominios.core.leituras_orm import base as leituras_base
from aluno.dominios.core.base import nome_completo
from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.dominios.treinos import servicos as servicos_treinos
from aluno.models_espelho import ExercicioEspelho, InstrutorEspelho, TreinoEspelho
from aluno.tests_b01 import DuasAcademiasBase


class SobrenomeCargaTests(DuasAcademiasBase):
    def contexto(self):
        return ContextoOperacao(academia=self.academia_a)

    def test_nome_completo_nao_duplica(self):
        self.assertEqual(nome_completo("Maria", "Silva"), "Maria Silva")
        self.assertEqual(nome_completo("Maria Silva", "Silva"), "Maria Silva")
        self.assertEqual(nome_completo("Maria", ""), "Maria")
        self.assertEqual(nome_completo("", "Silva"), "Silva")

    def test_cadastrar_instrutor_com_sobrenome(self):
        capturado = {}
        def criar(dados, fallback):
            capturado.update(dados)
            return 99
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(servicos_academia.escritas_orm,
                             "criar_instrutor", criar):
            servicos_academia.cadastrar_instrutor(
                self.contexto(),
                {"nome": "Ana", "sobrenome": "Souza",
                 "num_confef": "9", "telefone": "51",
                 "funcao": "Musculação", "email": "ana@exemplo.com"})
        self.assertEqual(capturado["sobrenome"], "Souza")

    def test_editar_instrutor_sobrenome_e_pre_0010_recusa(self):
        instrutor = self.dados["a"]["instrutor"]
        capturado = {}
        def atualizar(cod, dados, fallback):
            capturado.update(dados)
            return 1
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(servicos_academia.escritas_orm,
                             "atualizar_instrutor", atualizar):
            servicos_academia.editar_instrutor(
                self.contexto(), instrutor.cod_instrutor,
                {"nome": "Igor", "sobrenome": "Almeida"},
                lambda *a: None)
        self.assertEqual(capturado["sobrenome"], "Almeida")
        with patch.object(
                leituras_orm, "coluna_sobrenome_instrutor_existe",
                return_value=False):
            with self.assertRaises(ErroDominio) as erro:
                servicos_academia.cadastrar_instrutor(
                    self.contexto(),
                    {"nome": "Bia", "sobrenome": "Lima"})
        self.assertIn("0010", erro.exception.mensagem)
        self.assertFalse(InstrutorEspelho.objects.filter(
            nome="Bia").exists())

    def test_leitura_pre_0010_sem_sobrenome_nao_quebra(self):
        with patch.object(
                leituras_base, "coluna_sobrenome_instrutor_existe",
                return_value=False):
            query = leituras_orm._valores(
                InstrutorEspelho.objects.all(), InstrutorEspelho)
            self.assertNotIn("sobrenome", query.query.values_select)
            linhas = leituras_orm._normalizar(list(query))
        self.assertTrue(linhas)
        self.assertIsNone(linhas[0]["sobrenome"])
        self.assertEqual(linhas[0]["nome_completo"], linhas[0]["nome"])

    def _treino_exercicio(self, carga=20):
        aluno = self.dados["a"]["aluno"]
        instrutor = self.dados["a"]["instrutor"]
        treino = TreinoEspelho.objects.create(
            tipo_treino="A", cod_aluno=aluno,
            cod_instrutor=instrutor, academia_id=self.academia_a.pk,
            criado_em="2026-12-23T10:00:00Z")
        exercicio = ExercicioEspelho.objects.create(
            exercicio="Supino", serie=4, repeticao=10,
            intervalo="60s", carga=carga, cod_treino=treino,
            academia_id=self.academia_a.pk)
        return treino, exercicio

    def test_carga_vazia_none_e_negativa_recusada(self):
        treino, _ = self._treino_exercicio()
        dono = lambda cod: int(cod) == treino.cod_treino
        capturados = []
        def criar(itens, fallback):
            capturados.extend(itens)
            return len(itens)
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(servicos_treinos.escritas_orm,
                             "criar_exercicios", criar):
            servicos_treinos.adicionar_exercicios(
                self.contexto(),
                {"exercicios": [{
                    "cod_treino": treino.cod_treino,
                    "exercicio": "Rosca", "serie": 3,
                    "repeticao": 12, "intervalo": "45s",
                    "carga": ""}]},
                dono)
            with self.assertRaises(ErroDominio):
                servicos_treinos.adicionar_exercicios(
                    self.contexto(),
                    {"exercicios": [{
                        "cod_treino": treino.cod_treino,
                        "exercicio": "Rosca", "serie": 3,
                        "repeticao": 12, "intervalo": "45s",
                        "carga": -5}]},
                    dono)
        self.assertEqual(len(capturados), 1)
        self.assertIsNone(capturados[0]["carga"])

    def test_editar_exercicio_carga_so_instrutor_dono(self):
        treino, exercicio = self._treino_exercicio()
        instrutor = self.dados["a"]["instrutor"]
        usuario = get_user_model().objects.create_user("igor-carga")
        instrutor.id_auth = usuario
        instrutor.save(update_fields=["id_auth"])
        cliente = Client()
        session = cliente.session
        session.update({
            "user_id": usuario.pk, "username": usuario.username,
            "papel": "instrutor",
            "cod_instrutor": instrutor.cod_instrutor,
            "academia_id": self.academia_a.pk,
            "academia_nome": self.academia_a.nome})
        session.save()
        cliente.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
        capturado = {}
        def atualizar(cod, dados, fallback):
            capturado.update(dados)
            return 1
        with patch.object(base, "supabase", self.fake_tudo()), \
                patch.object(servicos_treinos.escritas_orm,
                             "atualizar_exercicio", atualizar), \
                patch.object(base, "treino_do_instrutor",
                             return_value=True), \
                patch.object(base, "_linha", side_effect=lambda t, c, cod: (
                    {"cod_exercicio": exercicio.cod_exercicio,
                     "cod_treino": treino.cod_treino}
                    if t == "exercicio" else
                    {"cod_treino": treino.cod_treino,
                     "cod_aluno": self.dados["a"]["aluno"].cod_aluno})):
            resposta = cliente.post(
                reverse("editar_exercicio", args=[exercicio.cod_exercicio]),
                data=json.dumps({
                    "exercicio": "Supino", "serie": 4,
                    "repeticao": 8, "intervalo": "90s",
                    "carga": 32.5}),
                content_type="application/json")
            self.assertEqual(resposta.status_code, 200, resposta.content[:500])
            negativa = cliente.post(
                reverse("editar_exercicio", args=[exercicio.cod_exercicio]),
                data=json.dumps({
                    "exercicio": "Supino", "serie": 4,
                    "repeticao": 8, "intervalo": "90s",
                    "carga": -1}),
                content_type="application/json")
            self.assertEqual(negativa.status_code, 400)
        self.assertEqual(capturado["carga"], 32.5)
        self.assertEqual(capturado["repeticao"], 8)
        # Outro instrutor nao edita.
        with self.assertRaises(ErroDominio) as erro:
            servicos_treinos.editar_exercicio(
                self.contexto(), exercicio.cod_exercicio,
                {"exercicio": "Supino", "serie": 4, "repeticao": 8,
                 "intervalo": "90s", "carga": 10},
                lambda cod: False)
        self.assertEqual(erro.exception.status, 403)


class Pre0010Tests(DuasAcademiasBase):
    """Schema sem instrutor.sobrenome: nenhuma rota pede a coluna."""

    def _pre_0010(self):
        from contextlib import ExitStack
        pilha = ExitStack()
        from aluno.dominios.contas import servicos_convite
        for modulo in (leituras_base, leituras_orm,
                       servicos_convite):
            pilha.enter_context(patch.object(
                modulo, "coluna_sobrenome_instrutor_existe",
                return_value=False))
        return pilha

    def _cliente_instrutor(self):
        instrutor = self.dados["a"]["instrutor"]
        usuario = get_user_model().objects.create_user("igor-pre0010")
        instrutor.id_auth = usuario
        instrutor.save(update_fields=["id_auth"])
        cliente = Client()
        session = cliente.session
        session.update({
            "user_id": usuario.pk, "username": usuario.username,
            "papel": "instrutor",
            "cod_instrutor": instrutor.cod_instrutor,
            "academia_id": self.academia_a.pk,
            "academia_nome": self.academia_a.nome})
        session.save()
        cliente.cookies[settings.SESSION_COOKIE_NAME] = \
            session.session_key
        return cliente, instrutor

    def test_completar_cadastro_instrutor_abre_e_recusa_sobrenome(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        cliente, instrutor = self._cliente_instrutor()
        nome_antes = instrutor.nome
        with self._pre_0010():
            with CaptureQueriesContext(connection) as consultas:
                resposta = cliente.get(reverse("completar_cadastro"), follow=True)
            self.assertEqual(resposta.status_code, 200)
            self.assertContains(resposta, "Complete seu cadastro")
            self.assertFalse(any(
                '"instrutor"."sobrenome"' in q["sql"]
                for q in consultas), consultas.captured_queries)
            # Sobrenome preenchido: recusa com aviso, sem salvar
            # nem o nome que veio junto (nada parcial).
            resposta = cliente.post(reverse("completar_cadastro"), {
                "nome": "Nome Trocado", "sobrenome": "Silva",
                "ciencia_privacidade": "on"}, follow=True)
            self.assertEqual(resposta.status_code, 200)
            self.assertContains(resposta, "Nome Trocado")
            self.assertContains(resposta, "0010")
            instrutor.refresh_from_db()
            self.assertEqual(instrutor.nome, nome_antes)
            # Sem sobrenome salva normal, sem pedir a coluna.
            with CaptureQueriesContext(connection) as consultas:
                resposta = cliente.post(
                    reverse("completar_cadastro"), {
                        "nome": nome_antes, "sobrenome": "",
                        "funcao": "Musculação",
                        "ciencia_privacidade": "on"})
            self.assertEqual(resposta.status_code, 302)
            self.assertFalse(any(
                '"instrutor"."sobrenome"' in q["sql"]
                for q in consultas))

    def test_fila_lgpd_convite_e_validar_admin_pre_0010(self):
        from types import SimpleNamespace
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from aluno.dominios.academia import onboarding
        from aluno.dominios.contas import servicos_convite
        from aluno.dominios.core import lgpd
        from aluno.models_plataforma import ConferenciaCadastro
        instrutor = self.dados["a"]["instrutor"]
        conferencia = ConferenciaCadastro.objects.create(
            academia=self.academia_a, papel="instrutor",
            cod_registro=instrutor.cod_instrutor,
            estado=ConferenciaCadastro.Estado.COMPLETADO,
            telefone_pendente="51999990000")
        with self._pre_0010():
            with CaptureQueriesContext(connection) as consultas:
                fila = onboarding.fila(self.academia_a)
                titular = lgpd.exportar_titular(
                    "instrutor", instrutor.cod_instrutor,
                    self.academia_a.pk)
                academia = lgpd.exportar_academia(self.academia_a)
                registro = servicos_convite._registro_primeiro_acesso(
                    SimpleNamespace(
                        papel="instrutor",
                        cod_registro=instrutor.cod_instrutor),
                    "default")
                self.assertIsNone(registro.sobrenome)
                onboarding.validar_admin(
                    self.academia_a, conferencia.pk, self.admin_a)
            self.assertTrue(fila)
            self.assertNotIn("sobrenome", titular["cadastro"])
            self.assertNotIn(
                "sobrenome", academia["instrutores"][0])
            self.assertFalse(any(
                '"instrutor"."sobrenome"' in q["sql"]
                for q in consultas), consultas.captured_queries)
        instrutor.refresh_from_db()
        self.assertEqual(instrutor.telefone, "51999990000")
