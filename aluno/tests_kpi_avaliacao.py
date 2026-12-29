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
                treinos_servicos.leituras_orm,
                'primeiras_avaliacoes_dos_alunos', return_value=[]), \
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
        self.assertNotIn('Alunos sem treino vigente', instrutor)
        self.assertIn('sem treino vigente:', instrutor)
        self.assertIn('Cadastros aguardando sua conferência',
                      instrutor)
        self.assertIn("url 'conferencia_instrutor'", instrutor)
        self.assertIn('vigente(s) fora desta conta', instrutor)
        for termo in ('pagamento', 'mensalidade', 'faturamento',
                      'sem pagamento aprovado'):
            self.assertNotIn(termo, instrutor.lower())
        # Inativos continuam so no grafico de status.
        self.assertIn('Meus alunos por status', instrutor)
        self.assertIn('alunos_inativos', instrutor)


class KpiConferenciaEPendenciasTests(SimpleTestCase):
    def test_conferencia_conta_so_acionavel_pelo_instrutor(self):
        from aluno.dominios.academia.onboarding import (
            contar_estados_conferencia)
        resumo = contar_estados_conferencia([
            'pendente', 'completado', 'completado',
            'sinalizado', 'ok_instrutor', 'validado'])
        self.assertEqual(resumo, {
            'pendente': 1, 'aguardando_ok': 2,
            'divergencia': 1, 'total': 4})

    def test_pendencias_treino_no_card_existente(self):
        from datetime import date
        from aluno.dominios.academia.servicos_telas import (
            _resumo_pendencias_treino)
        alunos = [
            {'cod_aluno': 1, 'status': 'Ativo'},
            {'cod_aluno': 2, 'status': 'Ativo'},
            {'cod_aluno': 3, 'status': 'Ativo'},
            {'cod_aluno': 4, 'status': 'Ativo'},
            {'cod_aluno': 5, 'status': 'Inativo'},
        ]
        treinos = [
            {'cod_aluno': 2, 'cod_treino': 1,
             'data_inicio': '2026-11-01',
             'data_final': '2026-12-01'},
            {'cod_aluno': 3, 'cod_treino': 2,
             'data_inicio': '2026-12-01', 'data_final': None},
            {'cod_aluno': 4, 'cod_treino': 3,
             'data_inicio': '2026-12-01',
             'data_final': '2027-02-01'},
        ]
        resumo = _resumo_pendencias_treino(
            alunos, treinos, date(2026, 12, 24))
        self.assertEqual(resumo['sem_treino'], 1)
        self.assertEqual(resumo['vencido'], 1)
        self.assertEqual(resumo['sem_validade'], 1)
        self.assertEqual(resumo['vigente'], 1)
        self.assertEqual(resumo['pendentes'], 3)


class TendenciaValidadeTests(SimpleTestCase):
    def test_tendencia_7d_contra_semana_anterior(self):
        from datetime import date
        # Hoje 28/12: treino vencido (validade 20/12). Sete dias
        # atras (21/12) ele ja estava vencido: delta 0. Outro
        # aluno vence em 02/01: hoje vencendo, semana atras
        # vigente: delta +1 em vencendo.
        treinos = [
            {'cod_aluno': 1, 'cod_treino': 1,
             'data_inicio': '2026-11-20', 'data_final': '2026-12-20'},
            {'cod_aluno': 2, 'cod_treino': 2,
             'data_inicio': '2026-12-02', 'data_final': '2027-01-02'},
            # Lancado depois da referencia: nao entra no passado.
            {'cod_aluno': 3, 'cod_treino': 3,
             'data_inicio': '2026-12-27', 'data_final': '2026-12-27'},
        ]
        resumo = resumo_validade(treinos, [], hoje=date(2026, 12, 28))
        self.assertEqual(resumo['treinos']['vencendo'], 1)
        self.assertEqual(resumo['treinos']['vencido'], 2)
        self.assertEqual(
            resumo['treinos']['tendencia_7d'],
            {'vencendo': 1, 'vencido': 1})
