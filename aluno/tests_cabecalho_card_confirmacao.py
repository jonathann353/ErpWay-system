"""Cabecalho clicavel, card de foto e animacao pos-confirmacao."""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from .dominios.core.dispositivo_views import _destino_animavel


def _ler(*partes):
    return (Path(settings.BASE_DIR).joinpath(*partes)
            .read_text(encoding="utf-8"))


def _sessao(client, papel, **extra):
    sessao = client.session
    sessao.update({"user_id": 1, "username": "teste", "papel": papel})
    sessao.update(extra)
    sessao.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = sessao.session_key


class CabecalhoCardTests(SimpleTestCase):
    def test_todos_papeis_cabecalho_clicavel_e_card(self):
        instrutor = _ler("templates", "instrutor", "dashboard.html")
        admin = _ler("templates", "aluno", "dashboard.html")
        aluno = _ler("templates", "aluno", "perfil.html")
        dono = _ler("templates", "plataforma", "dono.html")
        for texto in (instrutor, admin, aluno):
            self.assertIn('class="pv-quem-botao"', texto)
            self.assertIn('aria-label="Abrir meus dados"', texto)
            self.assertIn("pv-pessoa-card", texto)
            self.assertIn("pv-pessoa-foto", texto)
        self.assertIn('data-abrir-modal="modal-dados-dono"', dono)
        self.assertIn("dono-pessoa-card", dono)

    def test_ver_editar_aluno_e_instrutor_com_iniciais(self):
        instrutor = _ler("templates", "instrutor", "dashboard.html")
        admin = _ler("templates", "aluno", "dashboard.html")
        for marcador in (
                'id="verFotoInicial"', 'id="editFoto"',
                'id="editFotoInicial"', "verStatusResumo",
                "editTreinoResumo"):
            self.assertIn(marcador, instrutor)
        for marcador in (
                'id="verAlunoFotoInicial"', 'id="editarAlunoFoto"',
                'id="verInstrutorFotoInicial"',
                'id="editarInstrutorFoto"', "preencherCardPessoa"):
            self.assertIn(marcador, admin)
        # Privacidade do instrutor: card nao traz documento/financeiro.
        trecho = instrutor[instrutor.index('id="verAlunoModal"'):
                           instrutor.index('id="editarAlunoModal"')]
        self.assertNotIn("documento", trecho.lower())
        self.assertNotIn("mensalidade", trecho.lower())

    def test_css_foto_nome_maiores_e_papel_menor(self):
        css = _ler("static", "css", "identidade.css")
        self.assertIn(".pv-who .pv-avatar{width:64px;height:64px", css)
        self.assertIn(".pv-who b{font-family:Sora", css)
        self.assertIn("font-size:19px", css)
        self.assertIn(".pv-who span{font-size:12.5px", css)
        self.assertIn("width:56px;height:56px", css)
        self.assertIn(".pv-pessoa-foto{width:96px;height:96px", css)
        self.assertIn(".pv-quem-botao:focus-visible", css)


class ConfirmacaoAnimacaoTests(SimpleTestCase):
    def test_destino_animavel_so_pagina_interna(self):
        self.assertTrue(_destino_animavel("/dashboard/"))
        self.assertTrue(_destino_animavel("/dono/"))
        self.assertFalse(_destino_animavel("https://exemplo.invalid/"))
        self.assertFalse(_destino_animavel("//exemplo.invalid/"))
        self.assertFalse(_destino_animavel("/meus-dados/exportar.json"))
        self.assertFalse(_destino_animavel("/api/catalogo-exercicios/"))
        self.assertFalse(_destino_animavel("/confirmar-dispositivo/"))
        self.assertFalse(_destino_animavel("/bem-vindo/"))

    def test_dono_tem_animacao_e_destino_da_propria_area(self):
        _sessao(self.client, "dono_plataforma",
                animacao_destino="/dashboard/")
        resposta = self.client.get(reverse("bem_vindo"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Área do dono")
        self.assertContains(resposta, 'href="/dono/"')
        self.assertNotContains(resposta, 'href="/dashboard/"')

    def test_academia_nao_anima_para_area_do_dono(self):
        _sessao(self.client, "aluno", cod_aluno=5,
                animacao_destino="/dono/")
        resposta = self.client.get(reverse("bem_vindo"))
        self.assertContains(resposta, 'href="/perfil/5/"')
        self.assertNotContains(resposta, 'href="/dono/"')
