"""Base da avaliacao: altura fixa da primeira; meta/obs editaveis."""
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from aluno.dominios.academia import servicos_telas
from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.dominios.treinos import servicos as treinos_servicos


def _salvar(dados, primeiras):
    capturado = {}
    contexto = ContextoOperacao(
        ator=('instrutor', 9, 'Instrutor'),
        notificar=lambda *a, **k: None)
    with patch.object(
            treinos_servicos.leituras_orm,
            'coluna_validade_avaliacao_existe', return_value=True), \
         patch.object(
            treinos_servicos.leituras_orm,
            'primeiras_avaliacoes_dos_alunos',
            return_value=primeiras), \
         patch.object(
            treinos_servicos.escritas_orm, 'salvar_avaliacao',
            side_effect=lambda avaliacao, fallback:
                capturado.update(avaliacao) or 1), \
         patch.object(
            treinos_servicos.base, '_linha',
            return_value={'nome': 'Lucas', 'sobrenome': 'Martins'}):
        treinos_servicos.salvar_avaliacao(
            contexto, 9, dados, lambda cod: True)
    return capturado


class AlturaFixaTests(SimpleTestCase):
    def test_proxima_avaliacao_altura_da_primeira_meta_obs_variaveis(self):
        # Formulario forjado tenta trocar a altura; meta e
        # observacoes novas (variaveis) sao as que valem.
        salvo = _salvar(
            {'cod_aluno': 5, 'data_avaliacao': '2026-12-28',
             'validade_ate': '2027-01-28', 'peso': 81,
             'altura': 1.95, 'imc': 999, 'meta': 75,
             'observacoes': 'Nova observação'},
            [{'id': 1, 'cod_aluno': 5,
              'data_avaliacao': '2026-11-01', 'altura': 1.80,
              'meta': 78, 'observacoes': 'Primeira'}])
        self.assertEqual(salvo['altura'], 1.80)
        self.assertEqual(salvo['imc'], 25.0)
        self.assertEqual(salvo['peso'], 81)
        self.assertEqual(salvo['meta'], 75)
        self.assertEqual(salvo['observacoes'], 'Nova observação')
        self.assertEqual(salvo['data_avaliacao'], '2026-12-28')

    def test_primeira_avaliacao_exige_altura(self):
        with self.assertRaises(ErroDominio):
            _salvar(
                {'cod_aluno': 5, 'data_avaliacao': '2026-12-28',
                 'validade_ate': '2027-01-28', 'peso': 81,
                 'altura': '', 'meta': 75, 'observacoes': ''},
                [])


class BaseNoDashboardTests(SimpleTestCase):
    def test_base_e_da_primeira_avaliacao(self):
        buscas = {
            'alunos': [{'cod_aluno': 5, 'nome': 'Lucas',
                        'status': 'Ativo'}],
            'instrutor': {}, 'treinos': ([], 'data_inicio'),
            'avaliacoes': [], 'agenda': [], 'planos': [],
        }
        extras = {
            'linhas': {}, 'ultimos': {},
            'primeiras_avaliacoes': [
                {'id': 1, 'cod_aluno': 5,
                 'data_avaliacao': '2026-11-01', 'altura': 1.80,
                 'meta': 78, 'observacoes': 'Primeira'},
                {'id': 2, 'cod_aluno': 5,
                 'data_avaliacao': '2026-12-01', 'altura': 1.95,
                 'meta': 75, 'observacoes': 'Segunda'},
            ],
        }
        with patch.object(
                servicos_telas.base, '_paralelo',
                side_effect=[buscas, extras]), \
             patch.object(
                servicos_telas.imagens, 'aplicar_fotos',
                return_value={}):
            contexto = servicos_telas.dados_dashboard_instrutor(9)
        self.assertEqual(
            contexto['avaliacao_base_por_aluno']['5'],
            {'altura': 1.80, 'meta': 78.0,
             'observacoes': 'Primeira'})

    def test_modal_preenche_e_trava_altura(self):
        html = Path(
            settings.BASE_DIR, 'templates', 'instrutor',
            'dashboard.html').read_text(encoding='utf-8')
        self.assertIn('avaliacao-base-por-aluno', html)
        self.assertIn('preencherBaseAvaliacao()', html)
        self.assertIn('altura.readOnly = base.altura != null', html)
        self.assertIn('Altura fixa da primeira avaliação.', html)
        self.assertIn("abrirAvaliacao('{{ aluno.cod_aluno }}')", html)
