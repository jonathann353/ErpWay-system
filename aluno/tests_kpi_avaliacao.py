"""Avaliacao avisa admin + KPI claro sem financeiro no instrutor."""
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from aluno.dominios.core.servicos import ContextoOperacao
from aluno.dominios.core.validade import resumo_validade
from aluno.dominios.treinos import servicos as treinos_servicos


class AvaliacaoNotificaAdminTests(SimpleTestCase):
    def test_aluno_e_admin_recebem_ator_nao(self):
        capturado = {}
        contexto = ContextoOperacao(
            ator=('instrutor', 9, 'Instrutor'),
            notificar=lambda dest, *a, **k: capturado.update(
                dest=dest, args=a, kwargs=k))
        dados = {'cod_aluno': 5, 'data_avaliacao': '2026-12-24',
                 'peso': 80, 'altura': 1.8, 'imc': 24.7,
                 'validade_ate': '2027-01-24'}
        with patch.object(
                treinos_servicos.leituras_orm,
                'coluna_validade_avaliacao_existe', return_value=True), \
             patch.object(
                treinos_servicos.escritas_orm, 'salvar_avaliacao',
                return_value=1), \
             patch.object(
                treinos_servicos.base, '_linha',
                return_value={'nome': 'Lucas', 'sobrenome': 'Martins'}):
            treinos_servicos.salvar_avaliacao(
                contexto, 9, dados, lambda cod: True)
        self.assertEqual(capturado['dest'],
                         [('aluno', 5), ('admin', None)])
        titulo, mensagem = capturado['args'][1], capturado['args'][2]
        self.assertIn('Você recebeu', mensagem['aluno'])
        self.assertIn('Lucas Martins', mensagem['admin'])


class KpiDescricaoTests(SimpleTestCase):
    def test_evolucao_historico_e_dois_ou_mais(self):
        resumo = resumo_validade([], [
            {'cod_aluno': 1, 'id': 1, 'data_avaliacao': '2026-12-24',
             'validade_ate': '2027-02-01', 'peso': 80}])
        self.assertEqual(resumo['avaliacoes']['vigente'], 1)
        self.assertEqual(
            resumo['evolucao']['alunos_com_historico'], 0)
        self.assertEqual(
            resumo['evolucao']['alunos_com_avaliacao'], 1)

    def test_templates_claros_e_instrutor_sem_financeiro(self):
        base = Path(settings.BASE_DIR) / 'templates'
        admin = (base / 'aluno/dashboard.html').read_text(
            encoding='utf-8')
        instrutor = (base / 'instrutor/dashboard.html').read_text(
            encoding='utf-8')
        self.assertIn('vigente(s) fora desta conta', admin)
        self.assertIn('de cada 100 visitantes que compareceram',
                      admin)
        self.assertIn('Alunos sem treino vigente', instrutor)
        self.assertIn('vigente(s) fora desta conta', instrutor)
        for termo in ('pagamento', 'mensalidade', 'faturamento',
                      'sem pagamento aprovado'):
            self.assertNotIn(termo, instrutor.lower())
        # Inativos continuam so no grafico de status.
        self.assertIn('Meus alunos por status', instrutor)
        self.assertIn('alunos_inativos', instrutor)
