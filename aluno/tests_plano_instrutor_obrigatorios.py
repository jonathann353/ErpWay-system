"""Plano/instrutor obrigatorios e estados vazios orientados.

Cadastro manual nao cria aluno orfao; ativar legado exige o
estado final completo; aula experimental exige instrutor, mas
plano de interesse e aluno cadastrado continuam opcionais.
"""

from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse

from aluno.dominios.academia import servicos, views_admin
from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.tests_b01 import DuasAcademiasBase


class CadastroAlunoObrigatoriosTests(SimpleTestCase):
    def _cadastrar(self, **extra):
        dados = {
            'nome': 'Novo', 'email': 'novo@exemplo.com',
            'Cod_instrutor': '1', 'plano': '2',
            'status': 'true'}
        dados.update(extra)
        with patch.object(
                servicos.base, '_linha',
                side_effect=lambda tabela, campo, valor: {
                    tabela: valor}), \
                patch.object(
                    servicos.escritas_orm, 'criar_aluno',
                    return_value=99) as criar:
            resultado = servicos.cadastrar_aluno(
                ContextoOperacao(), dados)
        return resultado, criar

    def test_matriz_sem_plano_sem_instrutor_sem_ambos(self):
        for status in ('true', 'false'):
            for extra in ({'plano': ''}, {'Cod_instrutor': ''},
                          {'plano': '', 'Cod_instrutor': ''}):
                with self.subTest(status=status, extra=extra):
                    with patch.object(
                            servicos.escritas_orm, 'criar_aluno') as criar:
                        with self.assertRaises(ErroDominio) as erro:
                            servicos.cadastrar_aluno(
                                ContextoOperacao(), {
                                    'nome': 'Novo',
                                    'email': 'novo@exemplo.com',
                                    'Cod_instrutor': '1',
                                    'plano': '2',
                                    'status': status, **extra})
                    self.assertIn('instrutor e plano',
                                  erro.exception.mensagem)
                    criar.assert_not_called()

    def test_com_plano_e_instrutor_cadastra(self):
        resultado, criar = self._cadastrar()
        self.assertEqual(resultado.dados['cod_aluno'], 99)
        criar.assert_called_once()


class AtivarLegadoTests(SimpleTestCase):
    def _editar(self, antes, dados):
        def linha(tabela, campo, valor):
            if tabela == 'aluno':
                return antes
            return {campo: valor}
        with patch.object(servicos.base, '_linha',
                          side_effect=linha), \
                patch.object(
                    servicos.escritas_orm, 'atualizar_aluno') as atualizar:
            resultado = servicos.editar_aluno(
                ContextoOperacao(), 7, dados, True, False,
                lambda *args: None)
        return resultado, atualizar

    def test_ativar_sem_plano_ou_sem_instrutor_recusa(self):
        for antes, faltando in (
                ({'status': 'false', 'Cod_instrutor': 1,
                  'Cod_plano': None}, 'plano'),
                ({'status': 'false', 'Cod_instrutor': None,
                  'Cod_plano': 2}, 'instrutor'),
                ({'status': 'false', 'Cod_instrutor': None,
                  'Cod_plano': None}, 'instrutor e plano')):
            with self.subTest(faltando=faltando):
                with self.assertRaises(ErroDominio) as erro:
                    self._editar(antes, {
                        'nome': 'Legado', 'status': 'true'})
                self.assertIn(faltando, erro.exception.mensagem)

    def test_ativar_completando_vinculos_na_mesma_edicao(self):
        resultado, atualizar = self._editar(
            {'status': 'false', 'Cod_instrutor': None,
             'Cod_plano': None, 'sobrenome': ''},
            {'nome': 'Legado', 'status': 'true',
             'Cod_instrutor': '1', 'plano': '2'})
        self.assertIn('sucesso', resultado.mensagem)
        atualizar.assert_called_once()


class AulaExperimentalObrigatoriosTests(SimpleTestCase):
    def test_sem_instrutor_recusa_sem_plano_e_sem_aluno_agenda(self):
        contexto = ContextoOperacao(
            modulos={'aulas_experimentais': True})
        with self.assertRaises(ErroDominio):
            servicos.agendar_aula_experimental(contexto, {
                'nome': 'Visita', 'data_aula': '2026-12-26',
                'hora_aula': '10:00'})
        with patch.object(
                servicos.base, '_linha',
                return_value={'cod_instrutor': 1}), \
                patch.object(
                    servicos.escritas_orm,
                    'agendar_aula_experimental') as agendar:
            resultado = servicos.agendar_aula_experimental(
                contexto, {
                    'nome': 'Visita', 'cod_instrutor': '1',
                    'data_aula': '2026-12-26',
                    'hora_aula': '10:00'})
        self.assertIn('sucesso', resultado.mensagem)
        dados = agendar.call_args.args[0]
        self.assertIsNone(dados['cod_plano_interesse'])


class EstadosVaziosTests(DuasAcademiasBase):
    def test_dashboard_vazia_orienta_e_rotulos_manter_atual(self):
        contexto = {
            'alunos': [], 'instrutores': [], 'planos': [],
            'aulas_experimentais': [], 'aulas_detalhes': [],
            'pagamentos_recentes': [], 'instrutores_carga': [],
            'total_alunos': 0, 'total_ativos': 0,
            'total_inativos': 0, 'total_instrutores': 0,
            'faturamento_aprovado': 0, 'faturamento_pendente': 0,
            'qtd_aprovados': 0, 'qtd_pendentes': 0,
            'agenda_disponivel': True,
        }
        with patch.object(
                views_admin.servicos, 'dados_dashboard',
                return_value=([], contexto)):
            resposta = self.client.get(reverse('dashboard'))
        self.assertEqual(resposta.status_code, 200)
        for texto in (
                'Nenhum instrutor cadastrado ainda',
                'Nenhum plano cadastrado ainda',
                'Cadastrar instrutor', 'Cadastrar plano',
                'instrutor é obrigatório',
                'plano de interesse é opcional',
                'Manter instrutor atual', 'Manter plano atual'):
            self.assertContains(resposta, texto)
        self.assertNotContains(
            resposta, '<option value="">Sem instrutor</option>')
        self.assertNotContains(
            resposta, '<option value="">Sem plano</option>')
