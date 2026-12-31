"""Contrato do Inicio do admin (previa aprovada): 8 atalhos em
grade 4x2 e os 3 cards de "Precisa da sua atencao", com os
atalhos abrindo o modal da tela dona uma unica vez."""
from pathlib import Path

from django.test import SimpleTestCase

RAIZ = Path(__file__).resolve().parent.parent
ADMIN = (
    RAIZ / "app" / "src" / "screens" / "AdminScreens.tsx"
).read_text(encoding="utf-8")
APP = (RAIZ / "app" / "App.tsx").read_text(encoding="utf-8")


class InicioAdminTests(SimpleTestCase):
    def test_oito_atalhos_da_previa(self):
        for rotulo in (
            "Novo aluno", "Agendar aula", "Instrutor", "Planos",
            "Faturamento", "Relatório", "Importação", "Assinatura",
        ):
            self.assertIn(f'rotulo="{rotulo}"', ADMIN)
        self.assertEqual(ADMIN.count("<Atalho"), 8)
        # Grade 4x2: a largura vai no botao (na View interna ela
        # encolhia o item e quebrava a grade em 5+3).
        self.assertIn("atalhoBotao: { width: '25%' }", ADMIN)
        self.assertIn("style={styles.atalhoBotao}", ADMIN)
        self.assertIn("flexWrap: 'wrap'", ADMIN)
        # Sem legenda: so o icone; o rotulo e acessibilidade.
        self.assertNotIn("atalhoRotulo", ADMIN)

    def test_oito_cards_kpi_do_mesmo_tamanho(self):
        # Os 8 KPIs (2 paginas de 4) com altura fixa: com
        # minHeight, rotulo/detalhe de 2 linhas esticavam a
        # segunda pagina e os 4 ultimos ficavam maiores.
        self.assertEqual(ADMIN.count("<KpiAdmin"), 8)
        self.assertIn("height: 140", ADMIN)
        self.assertNotIn("minHeight: 104", ADMIN)
        # Respiro reservado para rotulo e detalhe de 2 linhas,
        # para o conteudo nao empurrar nem pular entre cards.
        self.assertIn("minHeight: 30", ADMIN)
        self.assertIn("minHeight: 32", ADMIN)

    def test_atalho_abre_modal_da_tela_dona(self):
        # Faturamento troca de aba; os outros sete levam o pedido
        # para a tela dona do modal, consumido uma unica vez.
        self.assertIn("aoAbrirAtalho('novo-aluno')", ADMIN)
        self.assertIn("aoAbrirAtalho('agendar')", ADMIN)
        self.assertIn("aoAbrirAtalho('assinatura')", ADMIN)
        self.assertIn("atalhoInicial", ADMIN)
        self.assertIn("modalInicial", ADMIN)
        self.assertIn("aoConsumirAtalho", ADMIN)
        self.assertIn("abrirAtalhoAdmin", APP)
        self.assertIn("setAtalhoAdmin(null)", APP)

    def test_cards_precisa_da_sua_atencao(self):
        self.assertIn('titulo="Precisa da sua atenção"', ADMIN)
        self.assertEqual(ADMIN.count("<CardAtencao"), 3)
        for titulo in (
            "Mensalidades pendentes",
            "Aulas experimentais de hoje",
            "Treinos vencendo ou vencidos",
        ):
            self.assertIn(f'titulo="{titulo}"', ADMIN)
        # Dados reais do mesmo payload do Inicio, sem inventar.
        self.assertIn("kpis.mensalidades_pendentes_fmt", ADMIN)
        self.assertIn("aulasHoje", ADMIN)
        self.assertIn("kpis.kpi_validade.treinos.vencendo", ADMIN)
