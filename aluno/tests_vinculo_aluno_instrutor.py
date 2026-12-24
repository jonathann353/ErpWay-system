"""Vinculo aluno-instrutor/plano: um valor so em todas as telas.

Caso do teste do zero: aluno mostrava o instrutor certo, admin
mostrava "Nao atribuido", instrutor nao salvava treino e editar
mantendo instrutor/plano atuais pedia vinculo de novo. Causa:
values() do ORM devolve cod_instrutor/cod_plano e a normalizacao
so traduzia as variantes com _id.
"""

from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from aluno.dominios.academia import servicos
from aluno.dominios.core import base
from aluno.dominios.core.leituras_orm.base import _normalizar_linha
from aluno.dominios.core.servicos import ContextoOperacao
from aluno.dominios.treinos import servicos as treinos


def _linha_aluno_orm():
    return _normalizar_linha({
        'cod_aluno': 1, 'nome': 'Lucas', 'sobrenome': 'Martins',
        'email': 'lucas@exemplo.com', 'status': 'true',
        'cod_instrutor': '1', 'cod_plano': '2',
    }, contexto='aluno')


class NormalizacaoVinculoTests(SimpleTestCase):
    def test_aluno_orm_vira_cod_instrutor_e_cod_plano_int(self):
        linha = _linha_aluno_orm()
        self.assertEqual(linha['Cod_instrutor'], 1)
        self.assertEqual(linha['Cod_plano'], 2)
        self.assertNotIn('cod_instrutor', linha)
        self.assertNotIn('cod_plano', linha)

    def test_treino_mantem_cod_instrutor_minusculo(self):
        linha = _normalizar_linha(
            {'cod_treino': 9, 'cod_aluno': '1',
             'cod_instrutor': '1'}, contexto='treino')
        self.assertEqual(linha['cod_instrutor'], 1)
        self.assertEqual(linha['cod_aluno'], 1)


class FluxoZeroVinculoTests(SimpleTestCase):
    def test_admin_ve_instrutor_e_editar_mantendo_atual(self):
        antes = _linha_aluno_orm()
        antes['status'] = 'false'

        def linha(tabela, campo, valor):
            if tabela == 'aluno':
                return antes
            return {campo: valor}

        with patch.object(servicos.base, '_linha',
                          side_effect=linha), \
                patch.object(
                    servicos.escritas_orm,
                    'atualizar_aluno') as atualizar:
            resultado = servicos.editar_aluno(
                ContextoOperacao(), 1,
                {'nome': 'Lucas', 'status': 'true'},
                True, False, lambda *args: None)
        self.assertIn('sucesso', resultado.mensagem)
        atualizar.assert_called_once()

    def test_instrutor_dono_salva_treino_outro_recusado(self):
        linha = _linha_aluno_orm()
        request = RequestFactory().get('/')
        request.session = {'papel': 'instrutor', 'cod_instrutor': '1'}
        with patch.object(base, '_linha', return_value=linha):
            self.assertTrue(base.aluno_do_instrutor(request, 1))
            request.session = {'papel': 'instrutor',
                               'cod_instrutor': 2}
            self.assertFalse(base.aluno_do_instrutor(request, 1))

        request.session = {'papel': 'instrutor', 'cod_instrutor': 1}
        with patch.object(base, '_linha', return_value=linha), \
                patch.object(
                    treinos.escritas_orm, 'criar_treino',
                    return_value=10) as criar, \
                patch.object(treinos, '_notificar'):
            resultado = treinos.adicionar_treino(
                ContextoOperacao(),
                {'cod_aluno': '1', 'tipo_treino': 'Peito',
                 'data_inicio': '2026-12-24',
                 'data_final': '2027-01-24',
                 'dia_semana': 'Quinta-feira'},
                1,
                lambda cod: base.aluno_do_instrutor(request, cod))
        self.assertEqual(resultado.dados['cod_treino'], 10)
        criar.assert_called_once()
