"""Fase 3: fronteiras da camada de servico, sem request.

Trial somente leitura, flag de modulo e limite de alunos
travam no servico tambem -- nao so no middleware/view.
"""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .dominios.academia import servicos as academia_servicos
from .dominios.academia import servicos_importacao
from .dominios.academia import servicos_relatorios
from .dominios.core.servicos import ContextoOperacao, ErroDominio
from .dominios.pagamentos import servicos as pagamentos_servicos
from .dominios.treinos import servicos as treinos_servicos


def _academia(somente_leitura=False, pk=1):
    return SimpleNamespace(pk=pk, somente_leitura=somente_leitura,
                           nome='Academia Teste', plano_saas='essencial')


class ContextoOperacaoTests(SimpleTestCase):
    def test_trial_vencido_recusa_escrita(self):
        contexto = ContextoOperacao(academia=_academia(True))
        with self.assertRaises(ErroDominio) as erro:
            contexto.exigir_escrita()
        self.assertEqual(erro.exception.status, 403)
        self.assertIn('somente leitura', erro.exception.mensagem)

    def test_sem_academia_legado_nao_trava(self):
        contexto = ContextoOperacao()
        contexto.exigir_escrita()  # nao levanta
        self.assertTrue(contexto.modulo_ativo('pix_manual'))

    def test_modulo_desligado_recusa_com_mensagem(self):
        contexto = ContextoOperacao(
            academia=_academia(), modulos={'pix_manual': False})
        with self.assertRaises(ErroDominio) as erro:
            contexto.exigir_modulo('pix_manual', 'Pix desligado.')
        self.assertEqual(erro.exception.mensagem, 'Pix desligado.')
        self.assertEqual(erro.exception.status, 403)


class ServicosSemRequestTests(SimpleTestCase):
    def test_pix_recusa_trial_e_flag_sem_request(self):
        contexto = ContextoOperacao(academia=_academia(True))
        with self.assertRaises(ErroDominio):
            pagamentos_servicos.gerar_pix(contexto, 1, {})
        contexto = ContextoOperacao(
            academia=_academia(), modulos={'pix_manual': False})
        with self.assertRaises(ErroDominio) as erro:
            pagamentos_servicos.gerar_pix(contexto, 1, {})
        self.assertIn('Pix está desativado', erro.exception.mensagem)

    def test_aula_experimental_recusa_flag_desligada(self):
        contexto = ContextoOperacao(
            academia=_academia(),
            modulos={'aulas_experimentais': False})
        with self.assertRaises(ErroDominio) as erro:
            academia_servicos.agendar_aula_experimental(contexto, {})
        self.assertIn('Aulas experimentais', erro.exception.mensagem)

    def test_cadastrar_aluno_recusa_no_limite_do_plano(self):
        academia = _academia()
        academia.limite_alunos_ativos = 100
        contexto = ContextoOperacao(academia=academia)
        with patch.object(academia_servicos.base,
                          '_alunos_ativos_agora', return_value=100), \
                patch.object(academia_servicos.base, '_linha',
                             return_value={'cod_instrutor': 1}):
            with self.assertRaises(ErroDominio) as erro:
                academia_servicos.cadastrar_aluno(contexto, {
                    'nome': 'Aluno', 'email': 'a@exemplo.com',
                    'Cod_instrutor': '1', 'plano': '1',
                    'status': 'true'})
        self.assertIn('limite', erro.exception.mensagem.lower())

    def test_marcar_exercicio_recusa_trial(self):
        contexto = ContextoOperacao(academia=_academia(True))
        with self.assertRaises(ErroDominio):
            treinos_servicos.marcar_exercicio(contexto, 1, 1, True)

    def test_relatorio_recusa_flag_desligada(self):
        contexto = ContextoOperacao(
            academia=_academia(), modulos={'relatorios_pdf': False})
        with self.assertRaises(ErroDominio):
            servicos_relatorios.pdf_relatorio_aluno(contexto, 1)

    def test_importacao_recusa_trial(self):
        contexto = ContextoOperacao(academia=_academia(True))
        with self.assertRaises(ErroDominio):
            servicos_importacao.acao_importacao(
                contexto, _academia(True), 'previa', {}, None, None)
