"""Contrato dos graficos do app (evolucao): area sem vazar,
barras alinhadas pela base e reguas nos eixos X e Y."""
from pathlib import Path

from django.test import SimpleTestCase

RAIZ = Path(__file__).resolve().parent.parent
UI = (RAIZ / "app" / "src" / "components" / "ui.tsx").read_text(
    encoding="utf-8")
ADMIN = (
    RAIZ / "app" / "src" / "screens" / "AdminScreens.tsx"
).read_text(encoding="utf-8")


class GraficosAppTests(SimpleTestCase):
    def test_area_da_linha_recortada_sem_retangulo_vazando(self):
        # A area antiga era uma coluna por ponto com largura do
        # passo inteiro: com 2 pontos virava um quadrado amarelo
        # vazando para fora do card.
        self.assertNotIn("larguraColuna", UI)
        self.assertIn("tiras", UI)
        self.assertIn("overflow: 'hidden'", UI)

    def test_barras_alinhadas_pela_base_com_reguas(self):
        self.assertIn("graficoEixoY", UI)
        self.assertIn("graficoEixoX", UI)
        self.assertIn("alignItems: 'flex-end'", UI)
        self.assertIn("borderBottomWidth: 1", UI)

    def test_linha_com_regua_y_e_datas_no_x(self):
        self.assertIn("graficoTickYLinha", UI)
        self.assertIn("graficoTickXLinha", UI)
        self.assertIn("escalaGrafico", UI)


    def test_graficos_do_admin_so_na_tela_inicial(self):
        # Pedido dele: grafico repetido em Alunos, Financeiro e
        # Agenda cansa; metricas ficam so no Inicio, com respiro
        # entre os dois cards.
        self.assertEqual(ADMIN.count("<GraficoAdmin"), 2)
        self.assertNotIn("alunos_plano", ADMIN)
        self.assertNotIn("aulas_status", ADMIN)
        self.assertIn("styles.metricas", ADMIN)
        self.assertIn("metricas: { gap: spacing.md }", ADMIN)
