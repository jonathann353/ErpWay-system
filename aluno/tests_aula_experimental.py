"""Funil da aula experimental: presenca, falta e conversao.

Admin e instrutor responsavel marcam presenca/falta e avisam
o outro lado; correcao e auditada sem duplicar; admin
converte visitante em aluno com dedupe, convite automatico
(servico de cadastro) e vinculo aula->aluno. Pre-0012 a
conversao recusa com aviso e a presenca funciona pelo status.
"""

from types import SimpleNamespace
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase

from aluno.dominios.academia import servicos
from aluno.dominios.core import leituras_orm
from aluno.dominios.core.leituras_orm import base as leituras_base
from aluno.dominios.core.servicos import (
    ContextoOperacao, ErroDominio, Resultado)
from aluno.models_espelho import AulaExperimentalEspelho


def _contexto(papel='admin', codigo=None, avisos=None, **extra):
    return ContextoOperacao(
        ator=(papel, codigo, papel.title()),
        notificar=lambda *args, **kwargs: (
            avisos.append((args, kwargs)) if avisos is not None
            else None),
        modulos={'aulas_experimentais': True}, **extra)


def _aula(**extra):
    aula = {
        'id': 7, 'nome': 'Luis Visitante',
        'email': 'luis@exemplo.com', 'telefone': '51999990000',
        'cod_instrutor': 3, 'cod_plano_interesse': 2,
        'objetivo': 'emagrecimento', 'status': 'agendada',
        'data_aula': '2026-12-26', 'hora_aula': '17:30',
    }
    aula.update(extra)
    return aula


class PresencaAulaTests(SimpleTestCase):
    def _marcar(self, contexto, resultado, aula=None):
        avisos = []
        contexto.notificar = lambda *a, **k: avisos.append(a)
        with patch.object(
                servicos, '_aula_do_tenant',
                return_value=aula or _aula()), \
                patch.object(
                    servicos.escritas_orm,
                    'atualizar_aula_experimental') as atualizar, \
                patch.object(servicos, '_auditar_aula') as auditar:
            resposta = servicos.registrar_presenca_aula(
                contexto, 7, resultado)
        return resposta, atualizar, auditar, avisos

    def test_instrutor_marca_presenca_e_avisa_admin(self):
        resposta, atualizar, auditar, avisos = self._marcar(
            _contexto('instrutor', 3), 'compareceu')
        self.assertIn('compareceu', resposta.mensagem)
        dados = atualizar.call_args.args[1]
        self.assertEqual(dados['status'], 'compareceu')
        self.assertEqual(dados['presenca_registrada_por'],
                         'instrutor')
        self.assertEqual(avisos[0][0], [('admin', None)])
        self.assertEqual(avisos[0][1], 'aula_presenca')
        auditar.assert_called_once()

    def test_admin_marca_falta_e_avisa_instrutor(self):
        _r, _a, _au, avisos = self._marcar(
            _contexto('admin'), 'faltou')
        self.assertEqual(avisos[0][0], [('instrutor', 3)])
        self.assertEqual(avisos[0][1], 'aula_falta')

    def test_instrutor_de_outra_aula_recusado(self):
        with patch.object(servicos, '_aula_do_tenant',
                          return_value=_aula()):
            with self.assertRaises(ErroDominio) as erro:
                servicos.registrar_presenca_aula(
                    _contexto('instrutor', 99), 7, 'compareceu')
        self.assertEqual(erro.exception.status, 403)

    def test_mesmo_estado_nao_duplica(self):
        resposta, atualizar, auditar, avisos = self._marcar(
            _contexto('admin'), 'compareceu',
            aula=_aula(status='compareceu'))
        self.assertTrue(resposta.dados['sem_mudanca'])
        atualizar.assert_not_called()
        auditar.assert_not_called()
        self.assertEqual(avisos, [])

    def test_correcao_falta_para_presenca_auditada(self):
        _r, _a, auditar, avisos = self._marcar(
            _contexto('admin'), 'compareceu',
            aula=_aula(status='faltou'))
        self.assertEqual(auditar.call_args.args[1],
                         'aula_presenca_corrigida')
        self.assertEqual(auditar.call_args.args[3]['de'], 'faltou')
        self.assertEqual(len(avisos), 1)

    def test_convertida_terminal_e_cancelamento(self):
        with patch.object(
                servicos, '_aula_do_tenant',
                return_value=_aula(status='convertida')):
            with self.assertRaises(ErroDominio):
                servicos.registrar_presenca_aula(
                    _contexto('admin'), 7, 'faltou')
        resposta, _a, _au, avisos = self._marcar(
            _contexto('instrutor', 3), 'cancelada')
        self.assertIn('cancelada', resposta.mensagem)
        self.assertEqual(avisos[0][1], 'aula_cancelada')

    def test_flag_desligada_e_trial_somente_leitura(self):
        contexto = _contexto('admin')
        contexto.modulos = {'aulas_experimentais': False}
        with self.assertRaises(ErroDominio):
            servicos.registrar_presenca_aula(
                contexto, 7, 'compareceu')
        contexto = _contexto(
            'admin',
            academia=SimpleNamespace(somente_leitura=True, pk=1))
        with self.assertRaises(ErroDominio):
            servicos.registrar_presenca_aula(
                contexto, 7, 'compareceu')


class ConversaoAulaTests(SimpleTestCase):
    def _converter(self, dados=None, existente=None,
                   coluna=True, aula=None):
        avisos = []
        contexto = _contexto('admin')
        contexto.notificar = lambda *a, **k: avisos.append(a)
        cadastro = Resultado(
            mensagem='Aluno cadastrado com sucesso! Convite '
                     'de primeiro acesso enviado.',
            dados={'cod_aluno': 42, 'nivel': 'success'})
        with patch.object(
                servicos, '_aula_do_tenant',
                return_value=aula or _aula(status='compareceu')), \
                patch.object(
                    servicos.leituras_orm,
                    'coluna_conversao_aula_existe',
                    return_value=coluna), \
                patch.object(servicos, '_aluno_existente',
                             return_value=existente), \
                patch.object(servicos, 'cadastrar_aluno',
                             return_value=cadastro) as cadastrar, \
                patch.object(
                    servicos.escritas_orm,
                    'atualizar_aula_experimental') as atualizar, \
                patch.object(servicos, '_auditar_aula'):
            resposta = servicos.converter_aula_em_aluno(
                contexto, 7, dados or {
                    'plano': '2', 'Cod_instrutor': '3'})
        return resposta, cadastrar, atualizar, avisos

    def test_converte_com_convite_e_vinculo(self):
        resposta, cadastrar, atualizar, avisos = self._converter()
        self.assertIn('Visitante convertido', resposta.mensagem)
        dados_cadastro = cadastrar.call_args.args[1]
        self.assertEqual(dados_cadastro['nome'], 'Luis')
        self.assertEqual(dados_cadastro['sobrenome'], 'Visitante')
        self.assertEqual(dados_cadastro['email'],
                         'luis@exemplo.com')
        self.assertIn('emagrecimento',
                      dados_cadastro['observacoes'])
        vinculo = atualizar.call_args.args[1]
        self.assertEqual(vinculo['status'], 'convertida')
        self.assertEqual(vinculo['cod_aluno_convertido'], 42)
        self.assertEqual(avisos[0][0], [('instrutor', 3)])
        self.assertEqual(avisos[0][1], 'aula_convertida')

    def test_dedupe_vincula_existente_sem_duplicar(self):
        resposta, cadastrar, atualizar, _avisos = self._converter(
            existente={'cod_aluno': 9, 'email': 'luis@exemplo.com'})
        cadastrar.assert_not_called()
        self.assertIn('já era aluno', resposta.mensagem)
        self.assertEqual(
            atualizar.call_args.args[1]['cod_aluno_convertido'], 9)

    def test_pre_0012_recusa_sem_criar_aluno(self):
        with patch.object(
                servicos, '_aula_do_tenant',
                return_value=_aula()), \
                patch.object(
                    servicos.leituras_orm,
                    'coluna_conversao_aula_existe',
                    return_value=False), \
                patch.object(servicos, 'cadastrar_aluno') as cad:
            with self.assertRaises(ErroDominio) as erro:
                servicos.converter_aula_em_aluno(
                    _contexto('admin'), 7, {'plano': '2'})
        self.assertIn('0012', erro.exception.mensagem)
        cad.assert_not_called()

    def test_instrutor_nao_converte_e_convertida_recusa(self):
        with self.assertRaises(ErroDominio) as erro:
            servicos.converter_aula_em_aluno(
                _contexto('instrutor', 3), 7, {})
        self.assertEqual(erro.exception.status, 403)
        with patch.object(
                servicos, '_aula_do_tenant',
                return_value=_aula(status='convertida')):
            with self.assertRaises(ErroDominio):
                servicos.converter_aula_em_aluno(
                    _contexto('admin'), 7, {})

    def test_dedupe_por_telefone_e_documento(self):
        alunos = [{'cod_aluno': 5, 'email': 'outro@exemplo.com',
                   'telefone': '(51) 99999-0000',
                   'documento': '123.456.789-00'}]
        with patch.object(servicos.leituras_orm, 'alunos',
                          return_value=alunos):
            # S06: telefone compartilhado sozinho nao vincula.
            self.assertIsNone(servicos._aluno_existente(
                '', '51999990000', ''))
            self.assertEqual(
                servicos._aluno_existente(
                    '', '', '12345678900')['cod_aluno'], 5)
            self.assertIsNone(servicos._aluno_existente(
                'novo@exemplo.com', '51888880000', '999'))


class KpiEPreparoAulaTests(SimpleTestCase):
    def test_kpi_presenca_e_conversao(self):
        aulas = [{'status': s} for s in (
            'agendada', 'compareceu', 'compareceu', 'faltou',
            'convertida', 'cancelada')]
        kpi = servicos.resumo_aulas_experimentais(aulas)
        self.assertEqual(kpi['compareceram'], 3)
        self.assertEqual(kpi['taxa_presenca'], 75)
        self.assertEqual(kpi['taxa_conversao'], 33)
        vazio = servicos.resumo_aulas_experimentais([])
        self.assertIsNone(vazio['taxa_presenca'])
        self.assertIsNone(vazio['taxa_conversao'])

    def test_preparo_papel_e_status(self):
        aulas, detalhes = servicos._preparar_aulas_experimentais(
            [_aula()], {3: 'Instrutor Um'},
            [{'id': 2, 'nome': 'Mensal'}], papel='admin')
        self.assertEqual(aulas[0]['status_label'], 'Agendada')
        self.assertTrue(detalhes[0]['pode_converter'])
        _a, detalhes = servicos._preparar_aulas_experimentais(
            [_aula()], {3: 'Instrutor Um'}, [], papel='instrutor')
        self.assertFalse(detalhes[0]['pode_converter'])

    def test_pre_0012_leitura_nao_seleciona_colunas_novas(self):
        capturado = {}

        class Query:
            def values(self, *campos):
                capturado['campos'] = campos
                return []

        with patch.object(
                leituras_base, 'coluna_conversao_aula_existe',
                return_value=False), \
                patch.object(
                    leituras_base, 'coluna_tenant_existe',
                    return_value=True):
            leituras_base._valores(
                Query(), AulaExperimentalEspelho)
        for campo in leituras_base.CAMPOS_CONVERSAO_AULA:
            self.assertNotIn(campo, capturado['campos'])
        self.assertIn('status', capturado['campos'])

    def test_modal_detalhe_botoes_mobile(self):
        _aulas, detalhes = servicos._preparar_aulas_experimentais(
            [_aula()], {3: 'Instrutor Um'}, [], papel='admin')
        pedido = RequestFactory().get('/dashboard/')
        html = render_to_string(
            'aula_experimental_detalhe.html',
            {'aulas_experimentais_detalhes': detalhes},
            request=pedido)
        self.assertIn('Confirmar presença', html)
        self.assertIn('Converter em aluno', html)
        self.assertIn('flex-wrap:wrap', html)
        self.assertIn('/presenca/', html)
