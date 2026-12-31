"""Padrao visual unico dos sete pontos conferidos no celular."""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class SetePontosVisuaisTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raiz = Path(settings.BASE_DIR)
        cls.css = (cls.raiz / "static/css/identidade.css").read_text()
        cls.admin = (cls.raiz / "templates/aluno/dashboard.html").read_text()
        cls.instrutor = (
            cls.raiz / "templates/instrutor/dashboard.html").read_text()
        cls.aluno = (cls.raiz / "templates/aluno/perfil.html").read_text()

    def test_agenda_admin_e_instrutor_mesmo_item(self):
        for tela in (self.admin, self.instrutor):
            self.assertIn("pv-agenda-info", tela)
            self.assertIn("pv-agenda-nome", tela)
            self.assertIn("pv-agenda-meta", tela)
            self.assertIn("Objetivo: {{ aula.objetivo }}", tela)
        self.assertIn(
            "grid-template-columns:76px minmax(0,1fr) auto", self.css)
        self.assertIn(".pv-agenda-row>.pv-pill{grid-column:2", self.css)

    def test_treino_e_exercicio_em_card_sem_id_exposto(self):
        for trecho in ("pv-treino-card", "pv-exercicio-card", "pv-chips",
                       "pv-chip-info", "statusTreino", "Pendente"):
            self.assertIn(trecho, self.instrutor)
        self.assertNotIn("<strong>ID:</strong>", self.instrutor)
        self.assertNotIn("Tipo: ${esc(treino.tipo_treino", self.instrutor)
        self.assertNotIn("Concluído: ${ex.concluido", self.instrutor)

    def test_mais_mesmo_backdrop_nos_tres_papeis(self):
        for tela in (self.admin, self.instrutor, self.aluno):
            self.assertIn('class="pv-mais-fundo hidden"', tela)
        self.assertEqual(self.css.count("background:rgba(0,0,0,.45)"), 1)
        self.assertNotIn("rgba(0,0,0,.62)", self.css)

    def test_rodape_componente_unico(self):
        rodape = (self.raiz / "templates/rodape.html").read_text()
        self.assertIn('© {% now "Y" %} ERP Way. Todos os direitos reservados.',
                      rodape)
        self.assertIn("Privacidade", rodape)
        self.assertIn("Termos", rodape)
        templates = list((self.raiz / "templates").rglob("*.html"))
        com_include = [
            p for p in templates
            if '{% include "rodape.html" %}' in p.read_text()]
        self.assertGreaterEqual(len(com_include), 18)
        for caminho in templates:
            if caminho.name in ("rodape.html", "base.html"):
                continue
            self.assertNotIn("Todos os direitos reservados",
                             caminho.read_text(), str(caminho))
        self.assertIn("body:has(.erp-bottombar) .pv-rodape", self.css)

    def test_relatorio_avaliacao_presenca_mini_kpi(self):
        self.assertIn("pv-relatorio-mini", self.admin)
        for rotulo in ("Compareceram", "Faltas", "Convertidas",
                       "Presença", "Conversão", "Avaliações"):
            self.assertIn(rotulo, self.admin)
        self.assertNotIn("compareceu(ram)", self.admin)
        self.assertIn(".pv-relatorio-mini{grid-template-columns:repeat(2",
                      self.css)
