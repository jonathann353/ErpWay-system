"""Notificacoes: matriz de destinatarios, lida/todas e sino.

Regra de Jonathan: quem recebe e quem precisa agir ou ter
ciencia; instrutor->aluno nao notifica admin, pagamento so
admin, ator nao recebe a propria e tenant/papel isolam.
"""

import json
import re
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from aluno.dominios.academia import servicos_importacao
from aluno.dominios.core import base, servicos_notificacoes, tenant
from aluno.dominios.core.servicos import ContextoOperacao
from aluno.models_espelho import NotificacaoEspelho

from .tests_b01 import DuasAcademiasBase


class FakeQueryNotif:
    def __init__(self, banco):
        self.banco = banco
        self.filtros = []
        self._update = None
        self._limite = None

    def select(self, *a, **k):
        return self

    def insert(self, linhas):
        for linha in linhas:
            linha = dict(linha)
            linha["id"] = len(self.banco) + 1
            linha.setdefault("lida", False)
            linha.setdefault("criado_em", "2026-12-24T15:00:00Z")
            self.banco.append(linha)
        self._resultado = linhas
        return self

    def update(self, payload):
        self._update = payload
        return self

    def eq(self, coluna, valor):
        self.filtros.append(
            lambda l: str(l.get(coluna)) == str(valor))
        return self

    def in_(self, coluna, valores):
        valores = {str(v) for v in valores}
        self.filtros.append(
            lambda l: str(l.get(coluna)) in valores)
        return self

    def is_(self, coluna, valor):
        self.filtros.append(lambda l: l.get(coluna) is None)
        return self

    def order(self, *a, **k):
        return self

    def limit(self, n):
        self._limite = n
        return self

    def execute(self):
        linhas = [l for l in self.banco
                  if all(f(l) for f in self.filtros)]
        if self._update is not None:
            for linha in linhas:
                linha.update(self._update)
            return SimpleNamespace(data=linhas)
        linhas = sorted(linhas, key=lambda l: -l["id"])
        if self._limite:
            linhas = linhas[:self._limite]
        return SimpleNamespace(data=[dict(l) for l in linhas])


class FakeSupabaseNotif:
    def __init__(self):
        self.banco = []

    def table(self, nome):
        assert nome == "notificacoes"
        return FakeQueryNotif(self.banco)


class NotificacoesBase(DuasAcademiasBase):
    def contexto(self, papel, codigo, nome):
        chamadas = []
        contexto = ContextoOperacao(
            academia=self.academia_a,
            ator=(papel, codigo, nome),
            notificar=lambda *a, **k: chamadas.append((a, k)))
        return contexto, chamadas

    def destinatarios(self, chamadas):
        return [a[0] for a, _k in chamadas]


class MatrizOnboardingTests(NotificacoesBase):
    def setUp(self):
        super().setUp()
        self.aluno = self.dados["a"]["aluno"]
        self.instrutor = self.dados["a"]["instrutor"]
        self.usuario_aluno = get_user_model().objects.create_user(
            "maria-notif")
        self.usuario_instrutor = \
            get_user_model().objects.create_user("igor-notif")

    def _completar_aluno(self):
        contexto, chamadas = self.contexto(
            "aluno", self.aluno.cod_aluno, "MariaA Silva")
        servicos_importacao.completar_cadastro(
            contexto, self.academia_a, "aluno",
            self.aluno.cod_aluno, {
                "nome": "MariaA", "sobrenome": "Silva",
                "documento": "52998224725",
                "data_nascimento": "1990-05-10",
                "telefone": "51999990000",
                "email": self.aluno.email,
                "ciencia_privacidade": "on",
            }, self.usuario_aluno)
        return chamadas

    def test_aluno_completou_so_instrutor_sem_admin(self):
        chamadas = self._completar_aluno()
        self.assertEqual(
            self.destinatarios(chamadas),
            [[("instrutor", self.instrutor.cod_instrutor)]])
        # Repetir salvar ja completado nao duplica o aviso.
        self.assertEqual(self._completar_aluno(), [])

    def test_ok_instrutor_avisa_admin_e_validar_avisa_titular(self):
        self._completar_aluno()
        contexto, chamadas = self.contexto(
            "instrutor", self.instrutor.cod_instrutor, "Igor A")
        servicos_importacao.acao_conferencia(
            contexto, self.academia_a,
            self.instrutor.cod_instrutor,
            {"acao": "ok", "cod_aluno": self.aluno.cod_aluno},
            self.usuario_instrutor)
        self.assertEqual(
            self.destinatarios(chamadas), [[("admin", None)]])
        from aluno.models_plataforma import ConferenciaCadastro
        conferencia = ConferenciaCadastro.objects.get(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.aluno.cod_aluno)
        contexto, chamadas = self.contexto(
            "admin", None, "Administração")
        servicos_importacao.acao_importacao(
            contexto, self.academia_a, "validar",
            {"conferencia_id": conferencia.pk}, None,
            self.admin_a)
        self.assertEqual(
            self.destinatarios(chamadas),
            [[("aluno", self.aluno.cod_aluno),
              ("instrutor", self.instrutor.cod_instrutor)]])

    def test_sinalizar_avisa_admin_e_aluno_e_devolver_aluno(self):
        self._completar_aluno()
        contexto, chamadas = self.contexto(
            "instrutor", self.instrutor.cod_instrutor, "Igor A")
        servicos_importacao.acao_conferencia(
            contexto, self.academia_a,
            self.instrutor.cod_instrutor,
            {"acao": "sinalizar",
             "cod_aluno": self.aluno.cod_aluno,
             "divergencia": "Plano errado"},
            self.usuario_instrutor)
        self.assertEqual(
            self.destinatarios(chamadas),
            [[("admin", None), ("aluno", self.aluno.cod_aluno)]])
        self.assertIn("Plano errado", chamadas[0][0][3]["aluno"])
        from aluno.models_plataforma import ConferenciaCadastro
        conferencia = ConferenciaCadastro.objects.get(
            academia=self.academia_a, papel="aluno",
            cod_registro=self.aluno.cod_aluno)
        contexto, chamadas = self.contexto(
            "admin", None, "Administração")
        servicos_importacao.acao_importacao(
            contexto, self.academia_a, "devolver",
            {"conferencia_id": conferencia.pk}, None,
            self.admin_a)
        self.assertEqual(
            self.destinatarios(chamadas),
            [[("aluno", self.aluno.cod_aluno),
              ("instrutor", self.instrutor.cod_instrutor)]])

    def test_instrutor_avisa_aluno_pendente_sem_admin(self):
        contexto, chamadas = self.contexto(
            "instrutor", self.instrutor.cod_instrutor, "Igor A")
        servicos_importacao.acao_conferencia(
            contexto, self.academia_a,
            self.instrutor.cod_instrutor,
            {"acao": "avisar", "cod_aluno": self.aluno.cod_aluno},
            self.usuario_instrutor)
        self.assertEqual(
            self.destinatarios(chamadas),
            [[("aluno", self.aluno.cod_aluno)]])
        self.assertEqual(chamadas[0][0][1], "cadastro_pendente")

    def test_instrutor_completou_avisa_admin(self):
        contexto, chamadas = self.contexto(
            "instrutor", self.instrutor.cod_instrutor, "Igor A")
        servicos_importacao.completar_cadastro(
            contexto, self.academia_a, "instrutor",
            self.instrutor.cod_instrutor, {
                "nome": "Igor A", "telefone": "51",
                "email": self.instrutor.email,
                "num_confef": "1", "funcao": "Musculação",
                "ciencia_privacidade": "on",
            }, self.usuario_instrutor)
        self.assertEqual(
            self.destinatarios(chamadas), [[("admin", None)]])


class GravarListarMarcarTests(NotificacoesBase):
    def test_gravar_dedup_ator_e_listar_formatado(self):
        fake = FakeSupabaseNotif()
        contexto = ContextoOperacao(
            academia=self.academia_a,
            ator=("instrutor", 2, "Igor A"))
        with tenant.escopo(self.academia_a.pk):
            total = servicos_notificacoes.gravar(
                contexto, fake,
                [("aluno", 5), ("aluno", 5), ("instrutor", 2),
                 ("admin", None)],
                "cadastro_pendente", "Falta completar seu cadastro",
                "Seu instrutor avisou que faltam dados.",
                "aluno", 5)
        self.assertEqual(total, 2)  # aluno + admin, sem o ator
        dados = servicos_notificacoes.listar(fake, "aluno", 5, 0)
        self.assertEqual(dados["nao_lidas"], 1)
        item = dados["itens"][0]
        self.assertEqual(item["estado"], "Nova")
        self.assertEqual(item["ator_papel_rotulo"], "Instrutor")
        self.assertEqual(item["origem"], "Completar cadastro")
        self.assertIn("Meu cadastro", item["acao"])
        self.assertEqual(
            item["destino"], "/perfil/5/?cadastro=aberto")
        self.assertEqual(item["quando"], "24/12/2026 às 12:00")
        # Outro aluno nao ve; admin ve a dele.
        self.assertEqual(
            servicos_notificacoes.listar(fake, "aluno", 6, 0)
            ["itens"], [])
        self.assertEqual(
            len(servicos_notificacoes.listar(
                fake, "admin", None, 0)["itens"]), 1)

    def test_marcar_uma_e_todas_so_do_destinatario(self):
        fake = FakeSupabaseNotif()
        contexto = ContextoOperacao(
            academia=self.academia_a, ator=("admin", None, "Admin"))
        servicos_notificacoes.gravar(
            contexto, fake, [("aluno", 5), ("aluno", 6)],
            "plano_editado", "Plano", "msg", "plano", 1)
        servicos_notificacoes.gravar(
            contexto, fake, [("aluno", 5)],
            "treino_novo", "Treino", "msg", "treino", 2)
        resultado = servicos_notificacoes.marcar_lidas(
            fake, "aluno", 5, {"ids": [1]})
        self.assertEqual(resultado, {"ok": True, "marcadas": 1})
        dados = servicos_notificacoes.listar(fake, "aluno", 5, 0)
        self.assertEqual(dados["nao_lidas"], 1)
        self.assertEqual(
            [i["estado"] for i in dados["itens"]],
            ["Nova", "Lida"])
        resultado = servicos_notificacoes.marcar_lidas(
            fake, "aluno", 5, {})
        self.assertEqual(resultado["marcadas"], 1)
        # Aluno 6 continua com a dele nova.
        self.assertEqual(
            servicos_notificacoes.listar(fake, "aluno", 6, 0)
            ["nao_lidas"], 1)

    def test_pagamento_destino_faturamento(self):
        item = servicos_notificacoes.formatar({
            "id": 9, "tipo": "pagamento_aprovado",
            "titulo": "Pagamento aprovado", "mensagem": "x",
            "ator_nome": "Mercado Pago", "ator_papel": "sistema",
            "criado_em": "2026-12-24T15:00:00Z", "lida": False,
        }, "admin", None)
        self.assertEqual(item["destino"], "/dashboard/?abrir=faturamento")
        self.assertEqual(item["origem"], "Pagamentos Pix")


class SinoCsrfTests(NotificacoesBase):
    def test_marcar_lidas_exige_e_aceita_csrf_embutido(self):
        cliente = Client(enforce_csrf_checks=True)
        self.entrar(self.admin_a, self.academia_a, cliente)
        with patch.object(base, "supabase", self.fake_tudo()):
            pagina = cliente.get(reverse("importacao"))
            self.assertEqual(pagina.status_code, 200)
            html = pagina.content.decode()
            self.assertIn('data-csrf="', html)
            self.assertIn("abrirNotificacoes", html)
            self.assertNotIn("document.cookie", html)
            self.assertNotIn("pv-notif-ponto", html)
            token = re.search(
                r'data-csrf="([^"]+)"', html).group(1)
            sem = cliente.post(
                reverse("notificacoes_lidas"),
                data=json.dumps({}),
                content_type="application/json")
            self.assertEqual(sem.status_code, 403)
            com = cliente.post(
                reverse("notificacoes_lidas"),
                data=json.dumps({}),
                content_type="application/json",
                HTTP_X_CSRFTOKEN=token)
            self.assertEqual(com.status_code, 200)
            self.assertTrue(com.json()["ok"])

    def test_sino_nas_telas_secundarias(self):
        with patch.object(base, "supabase", self.fake_tudo()):
            for rota in ("importacao", "meus_dados"):
                resposta = self.client.get(reverse(rota))
                self.assertContains(
                    resposta, 'id="modalNotificacoes"')
                self.assertContains(resposta, "Marcar todas como lidas")
                self.assertContains(resposta, "'Nova'")
                self.assertContains(resposta, "'Lida'")
