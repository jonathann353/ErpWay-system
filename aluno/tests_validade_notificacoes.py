"""Validade treino/avaliacao + notificacoes segunda pessoa.

Print do Jonathan (mobile): cards sobrepostos, texto em terceira
pessoa para o proprio aluno, destino generico e marcador Nova
amarelo. Regra nova: validade obrigatoria, KPI e aviso sem spam.
"""

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from aluno.dominios.core import servicos_notificacoes
from aluno.dominios.core.servicos import ContextoOperacao, ErroDominio
from aluno.dominios.core.validade import resumo_validade, status_validade
from aluno.dominios.treinos import servicos as treinos_servicos

HOJE = date(2026, 12, 24)


def linha(**kw):
    base = {
        'id': 1, 'tipo': 'cadastro_validado',
        'titulo': 'Cadastro validado pela administração',
        'mensagem': 'O cadastro de Lucas Martins foi validado e '
                    'fechado pela administração.',
        'ator_papel': 'admin', 'ator_nome': 'Admin',
        'entidade': 'aluno', 'entidade_codigo': 5,
        'destinatario_papel': 'aluno', 'destinatario_codigo': 5,
        'criado_em': '2026-12-24T15:00:00Z', 'lida': False,
    }
    base.update(kw)
    return base


class SegundaPessoaTests(SimpleTestCase):
    def test_aluno_ouve_seu_cadastro_nao_o_nome_dele(self):
        item = servicos_notificacoes.formatar(linha(), 'aluno', 5)
        self.assertEqual(item['titulo'], 'Seu cadastro foi validado')
        self.assertIn('O seu cadastro foi validado', item['mensagem'])
        self.assertNotIn('Lucas Martins', item['mensagem'])
        # Sem assunto para abrir: tocar so marca como lida.
        self.assertEqual(item['destino'], '')
        self.assertFalse(item['tem_destino'])

    def test_instrutor_sobre_aluno_mantem_nome_e_sem_destino(self):
        item = servicos_notificacoes.formatar(
            linha(), 'instrutor', 9)
        self.assertIn('Lucas Martins', item['mensagem'])
        self.assertEqual(item['destino'], '')

    def test_sinalizado_aluno_segunda_pessoa_com_destino(self):
        item = servicos_notificacoes.formatar(linha(
            tipo='cadastro_sinalizado',
            titulo='Divergência sinalizada no cadastro',
            mensagem='O instrutor sinalizou uma divergência no '
                     'cadastro de Lucas Martins: ajusta o telefone'),
            'aluno', 5)
        self.assertIn('seu cadastro', item['mensagem'])
        self.assertIn('ajusta o telefone', item['mensagem'])
        self.assertTrue(item['tem_destino'])
        self.assertIn('cadastro=aberto', item['destino'])

    def test_avaliacao_nova_voce_recebeu(self):
        item = servicos_notificacoes.formatar(linha(
            tipo='avaliacao_nova',
            titulo='Nova avaliação física registrada',
            mensagem='Sua avaliação física foi registrada.'),
            'aluno', 5)
        self.assertIn('Você recebeu uma nova avaliação',
                      item['mensagem'])
        self.assertEqual(item['destino'], '/perfil/5/')

    def test_gravar_texto_por_papel(self):
        gravadas = []
        contexto = ContextoOperacao(
            ator=('admin', None, 'Admin'))
        with patch.object(
                servicos_notificacoes.escritas_orm,
                'gravar_notificacoes',
                side_effect=lambda linhas, fb: gravadas.extend(linhas)
                or len(linhas)):
            servicos_notificacoes.gravar(
                contexto, object(),
                [('aluno', 5), ('instrutor', 9)],
                'cadastro_validado',
                {'aluno': 'Seu cadastro foi validado',
                 'instrutor': 'Cadastro do seu aluno validado'},
                {'aluno': 'O seu cadastro foi validado.',
                 'instrutor': 'O cadastro de Lucas foi validado.'},
                'aluno', 5)
        por_papel = {l['destinatario_papel']: l for l in gravadas}
        self.assertIn('Seu cadastro', por_papel['aluno']['titulo'])
        self.assertIn('Lucas', por_papel['instrutor']['mensagem'])


class PainelMobileContratoTests(SimpleTestCase):
    def test_css_sem_overlap_e_nova_verde(self):
        css = (Path(settings.BASE_DIR) / 'static/css/identidade.css'
               ).read_text(encoding='utf-8')
        self.assertIn('.pv-notif-item{flex:none;', css)
        self.assertIn('.pv-notif-estado.nova{background:#22c55e', css)

    def test_template_botao_abrir_so_com_destino(self):
        html = (Path(settings.BASE_DIR)
                / 'templates/notificacoes_sino.html'
                ).read_text(encoding='utf-8')
        self.assertIn('data-notif-abrir', html)
        self.assertIn('n.destino ?', html)
        self.assertIn('>Abrir</button>', html)
        self.assertIn('data-notif-marcar', html)


class ValidadeTests(SimpleTestCase):
    def test_estados(self):
        self.assertEqual(
            status_validade(None, HOJE)['estado'], 'sem_validade')
        self.assertEqual(
            status_validade('2027-02-01', HOJE)['estado'], 'vigente')
        vencendo = status_validade('2026-12-27', HOJE)
        self.assertEqual(vencendo['estado'], 'vencendo')
        self.assertEqual(vencendo['dias'], 3)
        self.assertIn('Vence em 3 dia(s)', vencendo['rotulo'])
        self.assertEqual(
            status_validade('2026-12-20', HOJE)['estado'], 'vencido')

    def test_resumo_ultimo_por_aluno_e_evolucao(self):
        resumo = resumo_validade(
            treinos=[
                {'cod_aluno': 1, 'cod_treino': 1,
                 'data_inicio': '2026-10-01',
                 'data_final': '2026-11-01'},
                {'cod_aluno': 1, 'cod_treino': 2,
                 'data_inicio': '2026-12-01',
                 'data_final': '2026-12-27'},
                {'cod_aluno': 2, 'cod_treino': 3,
                 'data_inicio': '2026-12-01', 'data_final': None},
            ],
            avaliacoes=[
                {'cod_aluno': 1, 'id': 1,
                 'data_avaliacao': '2026-11-01',
                 'validade_ate': '2026-12-01', 'peso': 80},
                {'cod_aluno': 1, 'id': 2,
                 'data_avaliacao': '2026-12-01',
                 'validade_ate': '2026-12-20', 'peso': 78},
            ], hoje=HOJE)
        self.assertEqual(resumo['treinos']['vencendo'], 1)
        self.assertEqual(resumo['treinos']['sem_validade'], 1)
        self.assertEqual(resumo['avaliacoes']['vencido'], 1)
        self.assertEqual(
            resumo['evolucao']['alunos_com_historico'], 1)
        self.assertEqual(
            resumo['evolucao']['variacao_peso_media'], -2.0)

    def _contexto(self):
        return ContextoOperacao(ator=('instrutor', 9, 'Instrutor'))

    def test_treino_sem_validade_recusa(self):
        with self.assertRaises(ErroDominio):
            treinos_servicos.adicionar_treino(
                self._contexto(),
                {'cod_aluno': 5, 'tipo_treino': 'A',
                 'dia_semana': 'segunda',
                 'data_inicio': '2026-12-24'},
                9, lambda cod: True)

    def test_treino_validade_antes_inicio_recusa(self):
        with self.assertRaises(ErroDominio):
            treinos_servicos.adicionar_treino(
                self._contexto(),
                {'cod_aluno': 5, 'tipo_treino': 'A',
                 'dia_semana': 'segunda',
                 'data_inicio': '2026-12-24',
                 'data_final': '2026-12-20'},
                9, lambda cod: True)

    def test_avaliacao_sem_validade_e_pre0011_recusam(self):
        dados = {'cod_aluno': 5, 'data_avaliacao': '2026-12-24',
                 'peso': 80, 'altura': 1.8, 'imc': 24.7}
        with self.assertRaises(ErroDominio):
            treinos_servicos.salvar_avaliacao(
                self._contexto(), 9, dados, lambda cod: True)
        dados['validade_ate'] = '2027-01-24'
        with patch.object(
                treinos_servicos.leituras_orm,
                'coluna_validade_avaliacao_existe',
                return_value=False):
            with self.assertRaises(ErroDominio) as ctx:
                treinos_servicos.salvar_avaliacao(
                    self._contexto(), 9, dados, lambda cod: True)
        self.assertIn('0011', str(ctx.exception))


class AvisosVencimentoTests(SimpleTestCase):
    def test_avisa_uma_vez_por_validade(self):
        servicos_notificacoes._avisos_cache.clear()
        gravadas = []
        treino = {
            'cod_treino': 7, 'cod_aluno': 5, 'cod_instrutor': 9,
            'data_inicio': '2026-12-01',
            'data_final': (HOJE + timedelta(days=3)).isoformat(),
        }
        with patch.object(
                servicos_notificacoes.leituras_orm, 'treinos_validade',
                return_value=[treino]), \
             patch.object(
                servicos_notificacoes.leituras_orm,
                'avaliacoes_validade', return_value=[]), \
             patch.object(
                servicos_notificacoes, '_avisos_existentes',
                return_value=set()), \
             patch.object(
                servicos_notificacoes.escritas_orm,
                'gravar_notificacoes',
                side_effect=lambda linhas, fb: gravadas.extend(linhas)
                or len(linhas)):
            gerados = servicos_notificacoes.gerar_avisos_validade(
                object(), 'aluno', 5, hoje=HOJE)
            # Segunda chamada dentro da janela: throttle, sem spam.
            de_novo = servicos_notificacoes.gerar_avisos_validade(
                object(), 'aluno', 5, hoje=HOJE)
        self.assertEqual(gerados, 1)
        self.assertEqual(de_novo, 0)
        self.assertIn('Seu treino expira em 3 dia(s)',
                      gravadas[0]['mensagem'])
        item = servicos_notificacoes.formatar(
            {**gravadas[0], 'id': 1, 'criado_em': '2026-12-24T15:00:00Z',
             'lida': False}, 'aluno', 5)
        self.assertNotIn('[2026', item['mensagem'])
        self.assertEqual(item['destino'], '/perfil/5/')
