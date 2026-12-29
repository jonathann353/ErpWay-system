"""Contrato da tela de treino do app em dia sem treino.

Pedido de Jonathan (2026-12-28): se o dia selecionado nao tiver
treino, a parte de busca/filtros/exercicios/carga some inteira e
fica so o card indicativo (Treinos nao lancados/expiraram).
Progresso e timer seguem a mesma regra.
"""

from pathlib import Path

from django.test import SimpleTestCase


class DiaSemTreinoAppTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        raiz = Path(__file__).resolve().parent.parent
        cls.tela = (raiz / "app/src/screens/TreinoScreen.tsx").read_text(
            encoding="utf-8"
        )
        cls.derivados = (raiz / "app/src/lib/derivados.ts").read_text(
            encoding="utf-8"
        )

    def test_sem_treino_so_card_indicativo(self):
        tela = self.tela
        inicio_sem = tela.index("{!treinoDia ? (")
        card = tela.index("styles.semTreino", inicio_sem)
        ramo_com_treino = tela.index(") : (", card)
        # Tudo do dia com treino fica depois do ramo sem treino,
        # dentro do ramo contrario: nada disso renderiza junto
        # com o card indicativo.
        for trecho in (
            "styles.treinoHero",          # progresso/anel/barra
            "<TimerDescanso />",          # timer de descanso
            "Buscar exercício deste dia",  # busca
            "Pendentes (",                # filtros
            "Exercícios do dia",          # lista de exercicios
            "Carga dos exercícios",       # grafico de carga
            "Ver próximo treino",         # botao proximo treino
        ):
            self.assertGreater(
                tela.index(trecho, ramo_com_treino),
                ramo_com_treino,
                trecho,
            )
            self.assertNotIn(trecho, tela[inicio_sem:ramo_com_treino])

    def test_trocar_de_dia_fecha_camadas_do_dia_anterior(self):
        selecionar = self.tela.split("function selecionarDia", 1)[1].split(
            "\n  }", 1
        )[0]
        for trecho in (
            "setBusca('')",
            "setFiltro('todos')",
            "setExercicioSheet(null)",
            "setTreinoAberto(null)",
            "setDescansando(null)",
        ):
            self.assertIn(trecho, selecionar)

    def test_validade_nao_espalha_treino_para_outros_dias(self):
        # Pedido de Jonathan (2026-12-28): treino valido de 27/12 a
        # 27/01 aparecia programado em 29, 30, 31... e a mesma
        # regra vale para os dias anteriores. Fora de hoje, so tem
        # treino o dia em que ele foi lancado exatamente
        # (data_inicio = dia); nos outros some tudo e fica o card
        # indicativo. Hoje mantem o treino vigente.
        corpo = self.derivados.split("export function treinoParaDia", 1)[1]
        corpo = corpo.split("\n}\n", 1)[0]
        self.assertIn(
            "const hoje = alvo === meioDia(referencia).getTime();", corpo
        )
        self.assertIn("if (!hoje) {", corpo)
        self.assertIn("if (inicio.getTime() !== alvo) continue;", corpo)
        # O ramo passado/futuro nao consulta a validade para cobrir
        # o dia; so o ramo de hoje usa data_final (treino vigente).
        ramo_outros = corpo.split("if (!hoje) {", 1)[1].split("} else {", 1)[0]
        self.assertNotIn("data_final", ramo_outros)
        ramo_hoje = corpo.split("} else {", 1)[1]
        self.assertIn("data_final", ramo_hoje)
        # Percentual da semana sai da mesma regra, com a mesma
        # referencia: dia sem treino lancado para ele e null
        # (mostra "-"), nunca 0%/100%.
        percentual = self.derivados.split(
            "export function percentualDoDia", 1
        )[1].split("\n}\n", 1)[0]
        self.assertIn(
            "const treino = treinoParaDia(treinos, dia, referencia);",
            percentual,
        )
        self.assertIn("if (!treino) return null;", percentual)

    def test_folha_e_player_nao_vazam_para_dia_sem_treino(self):
        self.assertIn(
            "visible={treinoDia !== null && exercicioSheet !== null}",
            self.tela,
        )
        self.assertIn(
            "visible={treinoDia !== null && treinoAtual !== null}",
            self.tela,
        )
