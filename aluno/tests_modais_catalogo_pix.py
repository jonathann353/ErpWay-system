"""Modais de todos os papeis, catalogo mesma origem e Pix.

Regressoes do print do staging (2026-12-26): Tailwind via CDN
bloqueado por SRI+crossorigin sem CORS, catalogo buscado direto
do raw.githubusercontent bloqueado pelo CSP e cancelar o proprio
Pix pendente preso no step-up generico de '/cancelar/'.
"""

import base64
import hashlib
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from aluno.dominios.core import base, middleware
from aluno.dominios.pagamentos import servicos as pagamentos_servicos
from aluno.dominios.treinos import servicos as treinos_servicos
from aluno.tests import FakeSupabase, sessao

BASE = Path(settings.BASE_DIR)
class TailwindLocalTest(SimpleTestCase):
    def test_css_compilado_nas_telas_sem_play(self):
        # Tailwind compilado no build: nada de Play no navegador
        # (era ele que exigia unsafe-eval na CSP).
        css = (BASE / "static/css/tailwind.css").read_text()
        for utilitario in (".hidden{", ".flex{", ".grid{"):
            self.assertIn(utilitario, css)
        self.assertFalse(
            (BASE / "static/vendor/tailwind-3.4.17.js").exists())
        for nome in ("aluno/dashboard.html", "aluno/perfil.html",
                     "instrutor/dashboard.html",
                     "dashboard_pagamentos.html"):
            texto = (BASE / "templates" / nome).read_text()
            self.assertIn("css/tailwind.css", texto, nome)
            self.assertNotIn("tailwind-3.4.17.js", texto, nome)
            self.assertNotIn("cdn.tailwindcss.com", texto, nome)

    def test_csp_sem_cdn_do_tailwind_e_connect_so_proprio(self):
        self.assertNotIn("cdn.tailwindcss.com", middleware.CSP_PADRAO)
        self.assertIn("connect-src 'self'", middleware.CSP_PADRAO)

    def test_modal_nao_depende_so_de_utilitario(self):
        css = (BASE / "static/css/identidade.css").read_text()
        self.assertIn(".hidden{display:none!important}", css)
        self.assertIn("overscroll-behavior:contain", css)
        self.assertIn(".pv-exercicio-campos", css)
        self.assertIn(".pv-resumo-treino", css)
        js = (BASE / "static/js/modais.js").read_text()
        for trecho in ("Escape", "aria-label", "Fechar",
                       "MutationObserver"):
            self.assertIn(trecho, js)


class CatalogoMesmaOrigemTest(SimpleTestCase):
    ITEM = {
        "nome": "Supino reto com barra", "slug": "supino-reto",
        "grupo": "peito", "equipamento": "barra", "nivel": "iniciante",
        "instrucoes": "Desca com controle.",
        "gif": "gifs/supino-reto.gif",
    }

    def test_aluno_e_instrutor_recebem_catalogo_com_gif_fixado(self):
        for papel, extra in (("aluno", {"cod_aluno": 5}),
                             ("instrutor", {"cod_instrutor": 2})):
            sessao(self.client, papel, **extra)
            with mock.patch.object(
                    treinos_servicos, "_catalogo_gifs",
                    return_value=[dict(self.ITEM)]):
                resposta = self.client.get(
                    reverse("catalogo_exercicios"),
                    HTTP_X_REQUESTED_WITH="fetch")
            self.assertEqual(resposta.status_code, 200, papel)
            dados = resposta.json()
            self.assertTrue(dados["disponivel"])
            item = dados["exercicios"][0]
            self.assertEqual(item["grupo"], "peito")
            self.assertEqual(item["equipamento"], "barra")
            self.assertTrue(item["gif_url"].startswith(
                treinos_servicos.CATALOGO_GIF_BASE))
            self.assertTrue(item["gif_url"].endswith(
                "gifs/supino-reto.gif"))

    def test_catalogo_indisponivel_e_honesto(self):
        sessao(self.client, "instrutor", cod_instrutor=2)
        with mock.patch.object(
                treinos_servicos, "_catalogo_gifs", return_value=[]):
            resposta = self.client.get(reverse("catalogo_exercicios"))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(),
                         {"exercicios": [], "disponivel": False})

    def test_dono_e_anonimo_nao_abrem_catalogo(self):
        self.assertEqual(
            self.client.get(reverse("catalogo_exercicios")).status_code,
            302)
        sessao(self.client, "dono_plataforma")
        self.assertEqual(
            self.client.get(reverse("catalogo_exercicios")).status_code,
            403)

    def test_telas_buscam_catalogo_da_propria_origem(self):
        for nome in ("instrutor/dashboard.html", "aluno/perfil.html"):
            texto = (BASE / "templates" / nome).read_text()
            self.assertIn("catalogo_exercicios", texto, nome)
            self.assertNotIn("raw.githubusercontent.com", texto, nome)


class ModalTreinoExercicioTest(SimpleTestCase):
    def test_resumo_labels_e_selecao_manual(self):
        texto = (BASE / "templates/instrutor/dashboard.html").read_text()
        for trecho in ('id="resumoAlunoNome"', 'id="resumoTreinoNome"',
                       "atualizarResumoExercicio",
                       "selecaoManualExercicio(false)",
                       "pv-exercicio-linha", "pv-exercicio-campos",
                       ">Séries</label>", ">Repetições</label>",
                       ">Intervalo</label>", ">Carga (kg)</label>",
                       'id="treinoModalTitulo"',
                       'id="exercicioModalTitulo"'):
            self.assertIn(trecho, texto)

    def test_admin_sem_script_aninhado_do_convite(self):
        texto = (BASE / "templates/aluno/dashboard.html").read_text()
        self.assertNotIn("<script>\n{% if convite_reabrir %}", texto)
        self.assertIn('json_script:"convite-reabrir"', texto)

    def test_pagamento_tem_cancelar_e_fechar(self):
        texto = (BASE / "templates/pagamento_form.html").read_text()
        self.assertIn("Cancelar", texto)
        self.assertIn('aria-label="Fechar"', texto)
        qr = (BASE / "templates/pagamento_qrcode.html").read_text()
        self.assertIn("closeModal('modalQrCode')", qr)
        self.assertNotIn('aria-hidden="true"', qr)


@override_settings(ERP_VINCULO_DISPOSITIVO_ATIVO=True)
class PixSemStepUpTest(SimpleTestCase):
    def _sessao_aluno_sem_step_up(self):
        sessao(self.client, "aluno", cod_aluno=5,
               step_up_em=int(time.time()) - 3600)

    def test_aluno_cancela_proprio_pix_pendente_sem_step_up(self):
        self._sessao_aluno_sem_step_up()
        supabase = FakeSupabase({"pagamentos": [{
            "aluno": 5, "status": "pending", "mp_payment_id": "999",
            "valor": 149.9}]})
        notificacoes = []
        with mock.patch.object(
                middleware.dispositivos, "avaliar", return_value="ok"), \
                mock.patch.object(base, "supabase", supabase), \
                mock.patch.object(
                    pagamentos_servicos, "_cancelar_pix_local",
                    return_value=(True, "cancelled")), \
                mock.patch.object(
                    base, "_linha",
                    return_value={"nome": "Giovane",
                                  "sobrenome": "Bencke"}), \
                mock.patch.object(
                    base, "_notificar",
                    side_effect=lambda *a, **k: notificacoes.append(a)):
            resposta = self.client.post(
                "/pagamento/5/cancelar/999/",
                HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()["status"], "cancelled")
        # Notificacao so para o admin, nunca instrutor.
        self.assertEqual(len(notificacoes), 1)
        self.assertEqual(notificacoes[0][1], [("admin", None)])

    def test_acao_sensivel_de_verdade_continua_com_step_up_guiado(self):
        sessao(self.client, "admin",
               step_up_em=int(time.time()) - 3600)
        with mock.patch.object(
                middleware.dispositivos, "avaliar", return_value="ok"):
            resposta = self.client.post(
                "/Aluno/excluir/5/", HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(resposta.status_code, 403)
        self.assertIn("/confirmar-dispositivo/",
                      resposta.json()["step_up_url"])

    def test_cancelar_academia_do_dono_continua_sensivel(self):
        sessao(self.client, "dono_plataforma",
               step_up_em=int(time.time()) - 3600)
        with mock.patch.object(
                middleware.dispositivos, "avaliar", return_value="ok"):
            resposta = self.client.post(
                "/dono/academias/1/cancelar/",
                HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(resposta.status_code, 403)
        self.assertIn("step_up_url", resposta.json())


class CatalogoModalGradeTest(SimpleTestCase):
    """Print 2026-12-26: GIFs desalinhados, ajuda sobrepondo campos,
    catalogo sempre a mostra e card de exercicio sem excluir."""

    def setUp(self):
        self.texto = (BASE / "templates/instrutor/dashboard.html").read_text()
        self.css = (BASE / "static/css/identidade.css").read_text()

    def test_catalogo_e_modal_sobre_modal_com_busca_fixa(self):
        for trecho in ('id="catalogoModal"', "pv-modal-sobre",
                       'id="buscaCatalogo"', "pv-catalogo-busca",
                       "abrirCatalogoPara(campo)",
                       "fecharCatalogoExercicio()",
                       "digitarExercicioManualmente()",
                       "campoCatalogoAlvo.focus()"):
            self.assertIn(trecho, self.texto)
        # Catalogo nao fica mais aberto dentro do modal de exercicios.
        exercicios = self.texto.split('id="exercicioModal"')[1] \
            .split('id="catalogoModal"')[0]
        self.assertNotIn('id="catalogoResultados"', exercicios)
        self.assertNotIn('id="buscaCatalogo"', exercicios)

    def test_grade_duas_colunas_tres_linhas_gif_a_esquerda(self):
        self.assertIn(
            ".pv-catalogo-resultados{display:grid;"
            "grid-template-columns:repeat(2,minmax(0,1fr))", self.css)
        self.assertIn("grid-auto-rows:124px", self.css)
        self.assertIn("max-height:calc(3*124px", self.css)
        self.assertIn("overflow-y:auto", self.css)
        self.assertIn("align-items:flex-start;justify-content:flex-start",
                      self.css)
        self.assertNotIn(".pv-catalogo-resultados{grid-template-columns:1fr}",
                         self.css)

    def test_busca_filtra_nome_grupo_equipamento_nivel_sem_acento(self):
        for trecho in ("normalizarBusca", "normalize('NFD')",
                       "[ex.nome, ex.grupo, ex.equipamento, ex.nivel]"):
            self.assertIn(trecho, self.texto)

    def test_card_exercicio_tem_excluir_e_estado_vazio(self):
        for trecho in ("pv-excluir-exercicio", "excluirExercicio(botao)",
                       "renumerarExercicios()", 'id="exerciciosVazio"',
                       "Adicione pelo menos um exercício",
                       "reiniciarCardsExercicio()"):
            self.assertIn(trecho, self.texto)

    def test_modal_estruturado_sem_sobreposicao(self):
        for trecho in ("pv-modal-estruturado", "pv-modal-corpo",
                       "pv-modal-form"):
            self.assertIn(trecho, self.texto)
            self.assertIn(trecho, self.css)
        self.assertIn(
            ".pv-modal-estruturado .pv-modal-corpo{flex:1;min-height:0;"
            "overflow-y:auto", self.css)
        # Cabecalho/rodape sticky dos demais modais com fundo solido,
        # nunca degradê transparente sobre os campos.
        self.assertNotIn("82%,transparent", self.css)
        self.assertNotIn("84%,transparent", self.css)
