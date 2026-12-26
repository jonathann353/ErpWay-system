"""Animacoes de entrada e pos-login por papel.

Entrada/login na versao 1; pos-login admin variacao da 1,
instrutor versao 3 (grade KPI) e aluno versao 2 (barra).
Cards de admin/instrutor vem do banco no escopo do papel,
presenca sem aula resolvida e traco, erro de login nao
repete a animacao e destino externo guardado nao entra.
"""

from datetime import date
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase
from pathlib import Path
from django.urls import reverse

from .dominios.contas import animacao


def sessao(client, papel, **extra):
    session = client.session
    session["user_id"] = 1
    session["username"] = "teste"
    session["papel"] = papel
    session.update(extra)
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key


ALUNOS = [
    {"status": "true"}, {"status": True}, {"status": "Ativo"},
    {"status": "false"}, {"status": None},
]
TREINOS = [
    {"data_inicio": "2026-12-20", "data_final": "2027-01-20",
     "conclusao": False},
    {"data_inicio": "2026-12-26", "data_final": None,
     "conclusao": None},
    {"data_inicio": "2026-11-01", "data_final": "2026-12-01",
     "conclusao": False},
    {"data_inicio": "2026-12-20", "data_final": "2027-01-20",
     "conclusao": True},
    {"data_inicio": None, "data_final": None, "conclusao": False},
]
AULAS = [
    {"status": "compareceu"}, {"status": "convertida"},
    {"status": "faltou"}, {"status": "agendada"},
]


def _leituras(alunos=ALUNOS, treinos=TREINOS, aulas=AULAS):
    return (
        patch.object(animacao.leituras_orm, "alunos",
                     return_value=alunos),
        patch.object(animacao.leituras_orm, "alunos_do_instrutor",
                     return_value=alunos[:2]),
        patch.object(animacao.leituras_orm, "treinos_validade",
                     return_value=treinos),
        patch.object(animacao.leituras_orm, "aulas_experimentais",
                     return_value=aulas),
    )


class CardsReaisTests(SimpleTestCase):
    def test_admin_conta_ativos_vigentes_e_presenca(self):
        patches = _leituras()
        for item in patches:
            item.start()
        try:
            cards = animacao.cards_reais(
                "admin", hoje=date(2026, 12, 26))
        finally:
            for item in patches:
                item.stop()
        self.assertEqual(cards["alunos_ativos"], 3)
        self.assertEqual(cards["treinos_hoje"], 2)
        self.assertEqual(cards["presenca"], 67)

    def test_instrutor_escopo_proprio_e_presenca_sem_dado(self):
        patches = _leituras(aulas=[{"status": "agendada"}])
        for item in patches:
            item.start()
        try:
            cards = animacao.cards_reais(
                "instrutor", cod_instrutor=7,
                hoje=date(2026, 12, 26))
            animacao.leituras_orm.alunos_do_instrutor \
                .assert_called_once()
            args = animacao.leituras_orm.treinos_validade.call_args
            self.assertEqual(args.kwargs["cod_instrutor"], 7)
        finally:
            for item in patches:
                item.stop()
        self.assertEqual(cards["alunos_ativos"], 2)
        self.assertIsNone(cards["presenca"])

    def test_falha_de_leitura_vira_traco_sem_travar(self):
        with patch.object(animacao.leituras_orm, "alunos",
                          side_effect=RuntimeError("banco fora")):
            cards = animacao.cards_reais("admin")
        self.assertEqual(cards, {"alunos_ativos": None,
                                 "treinos_hoje": None,
                                 "presenca": None})


class TelaAnimacaoTests(SimpleTestCase):
    def test_login_tem_abertura_versao1(self):
        resposta = self.client.get(reverse("login"))
        self.assertContains(resposta, "data-animacao")
        self.assertContains(resposta, "animacoes.css")
        self.assertContains(resposta, "animacoes.js")
        self.assertContains(resposta, "Pular")
        self.assertContains(resposta, 'data-anim-modo="abertura"')
        self.assertContains(resposta, 'data-anim-espera="10000"')

    def test_erro_de_login_nao_repete_animacao(self):
        with patch(
                "aluno.dominios.contas.views.servicos.autenticar") \
                as autenticar:
            from aluno.dominios.core.servicos import ErroDominio
            autenticar.side_effect = ErroDominio(
                "Usuário ou senha inválidos.", status=200,
                dados={"limpar_sessao": True})
            resposta = self.client.post(
                reverse("login"),
                {"username": "x", "password": "y"})
        self.assertContains(resposta, "Usuário ou senha inválidos.")
        self.assertNotContains(resposta, "data-animacao")

    def test_admin_variacao1_com_cards(self):
        sessao(self.client, "admin",
               animacao_destino="/dashboard/")
        patches = _leituras()
        for item in patches:
            item.start()
        try:
            resposta = self.client.get(reverse("bem_vindo"))
        finally:
            for item in patches:
                item.stop()
        self.assertContains(resposta, "<canvas")
        self.assertContains(resposta, "Alunos ativos")
        self.assertContains(resposta, 'data-anim-valor="3"')
        self.assertContains(resposta, 'href="/dashboard/"')
        self.assertNotIn("animacao_destino", self.client.session)

    def test_instrutor_grade_kpi_com_cards(self):
        sessao(self.client, "instrutor", cod_instrutor=7,
               animacao_destino="/dashboard_instrutor/7/")
        patches = _leituras()
        for item in patches:
            item.start()
        try:
            resposta = self.client.get(reverse("bem_vindo"))
        finally:
            for item in patches:
                item.stop()
        self.assertContains(resposta, "anim-grade")
        self.assertContains(resposta, "anim-grafico")
        self.assertContains(resposta, "Treinos hoje")
        self.assertContains(resposta, "Presença")

    def test_aluno_barra_sem_cards(self):
        sessao(self.client, "aluno", cod_aluno=5,
               animacao_destino="/perfil/5/")
        resposta = self.client.get(reverse("bem_vindo"))
        self.assertContains(resposta, "anim-haltere")
        self.assertContains(resposta, 'href="/perfil/5/"')
        self.assertNotContains(resposta, "Alunos ativos")

    def test_sem_sessao_volta_login_e_destino_externo_nao_entra(self):
        resposta = self.client.get(reverse("bem_vindo"))
        self.assertEqual(resposta.url, reverse("login"))
        sessao(self.client, "admin",
               animacao_destino="https://exemplo.invalid/roubo")
        patches = _leituras()
        for item in patches:
            item.start()
        try:
            resposta = self.client.get(reverse("bem_vindo"))
        finally:
            for item in patches:
                item.stop()
        self.assertNotContains(resposta, "exemplo.invalid")
        self.assertContains(resposta, 'href="/dashboard/"')


class ProgressoRealTests(SimpleTestCase):
    def test_login_sem_comentario_vazando_e_com_progresso(self):
        resposta = self.client.get(reverse("login"))
        self.assertNotContains(resposta, "{#")
        self.assertContains(resposta, "data-anim-progresso")
        self.assertContains(resposta, "data-anim-etapa")

    def test_nenhum_template_com_comentario_multilinha(self):
        base = Path(settings.BASE_DIR) / "templates"
        vazando = []
        for arquivo in base.rglob("*.html"):
            for numero, linha in enumerate(
                    arquivo.read_text(encoding="utf-8").splitlines(), 1):
                if "{#" in linha and "#}" not in linha:
                    vazando.append(f"{arquivo.name}:{numero}")
        self.assertEqual(vazando, [])

    def test_pos_login_progresso_e_preload_da_tela(self):
        sessao(self.client, "aluno", cod_aluno=5,
               animacao_destino="/perfil/5/")
        resposta = self.client.get(reverse("bem_vindo"))
        self.assertContains(resposta, "data-anim-progresso")
        self.assertContains(resposta, "Validando a sessão")
        self.assertContains(resposta, 'content="20;url=/perfil/5/"')
        js = (Path(settings.BASE_DIR) / "static" / "js"
              / "animacoes.js").read_text(encoding="utf-8")
        self.assertIn("fetch(destino", js)
        self.assertIn("preCarregarAtivos", js)
        self.assertIn("document.write(htmlPronto)", js)


class FechamentoTests(SimpleTestCase):
    def test_logout_encerra_sessao_e_mostra_fechamento_10s(self):
        sessao(self.client, "admin")
        resposta = self.client.post(reverse("logout"))
        self.assertEqual(resposta.status_code, 200)
        self.assertNotIn("papel", self.client.session)
        self.assertContains(resposta, 'data-anim-modo="fechamento"')
        self.assertContains(resposta, 'data-anim-espera="10000"')
        self.assertContains(resposta, 'content="10;url=/"')
        self.assertContains(resposta, "Pular")

    def test_logout_dono_fechamento_para_login_dono(self):
        sessao(self.client, "dono_plataforma")
        resposta = self.client.post(reverse("dono_logout"))
        self.assertEqual(resposta.status_code, 200)
        self.assertNotIn("papel", self.client.session)
        self.assertContains(
            resposta, 'content="10;url=/dono/login/"')

    def test_pos_login_tempo_inalterado_e_pular_imediato(self):
        sessao(self.client, "aluno", cod_aluno=5,
               animacao_destino="/perfil/5/")
        resposta = self.client.get(reverse("bem_vindo"))
        self.assertContains(resposta, 'data-anim-modo="pos-login"')
        self.assertContains(resposta, 'data-anim-espera="2600"')
        js = (Path(settings.BASE_DIR) / "static" / "js"
              / "animacoes.js").read_text(encoding="utf-8")
        self.assertIn('modo === "abertura"', js)
        self.assertIn('modo === "fechamento"', js)
        self.assertIn("Pular e imediato", js)


class FundoAnimadoLoginTests(SimpleTestCase):
    def test_fundo_atras_do_login_sem_bloquear(self):
        resposta = self.client.get(reverse("login"))
        self.assertContains(resposta, "data-login-fundo")
        self.assertContains(resposta, 'aria-hidden="true"')
        css = (Path(settings.BASE_DIR) / "static" / "css"
               / "animacoes.css").read_text(encoding="utf-8")
        self.assertIn(".login-fundo-animado{position:fixed", css)
        self.assertIn("pointer-events:none", css)
        self.assertIn("body.login-com-fundo .erp-auth-split", css)
        js = (Path(settings.BASE_DIR) / "static" / "js"
              / "animacoes.js").read_text(encoding="utf-8")
        self.assertIn("data-login-fundo", js)
        self.assertIn("document.hidden", js)
        self.assertIn("prefers-reduced-motion", js)
