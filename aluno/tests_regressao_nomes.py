"""Regressao: nomes indefinidos que os testes nao pegavam.

A captura da demonstracao visual (2026-12-23) achou dois
NameError reais no head 8f8cfde: faltava ``import time`` no
catalogo de GIFs (treino sumia da tela do aluno) e faltavam
``parser``/``FUSO_SP`` ao preparar aulas experimentais
(dashboard do admin quebrava com aula experimental).

Estes testes exercitam os dois caminhos reais dos servicos e
ainda varrem todo o Python do ERP atras de nome global
referenciado e nao definido, para o padrao nao voltar.
"""

import ast
import json
import builtins
import symtable
from pathlib import Path
from unittest.mock import Mock, patch

from django.conf import settings
from django.test import SimpleTestCase

from .dominios.academia import servicos as academia_servicos
from .dominios.treinos import servicos as treinos_servicos


class CatalogoGifsRegressaoTests(SimpleTestCase):
    def setUp(self):
        self._cache = dict(treinos_servicos._catalogo_gif_cache)
        self._memo = dict(treinos_servicos._gif_memo)
        treinos_servicos._catalogo_gif_cache.update(
            quando=0, itens=[], tentativa=0)
        treinos_servicos._gif_memo.clear()

    def tearDown(self):
        treinos_servicos._catalogo_gif_cache.clear()
        treinos_servicos._catalogo_gif_cache.update(self._cache)
        treinos_servicos._gif_memo.clear()
        treinos_servicos._gif_memo.update(self._memo)

    def test_catalogo_e_gif_do_treino_do_aluno(self):
        resposta = Mock()
        resposta.content = json.dumps([{
            'nome': 'Supino reto com barra',
            'slug': 'supino-reto-com-barra',
            'gif': 'supino-reto.gif',
            'instrucoes': 'Desca a barra ate o peito.',
        }]).encode()
        with patch.object(treinos_servicos.requests, 'get',
                          return_value=resposta):
            itens = treinos_servicos._catalogo_gifs()
            gif, instrucao = treinos_servicos.gif_do_exercicio(
                'Supino reto com barra')
        self.assertEqual(len(itens), 1)
        self.assertTrue(gif.endswith('supino-reto.gif'))
        self.assertIn('peito', instrucao)


class AulasExperimentaisRegressaoTests(SimpleTestCase):
    def test_dashboard_prepara_aula_com_criado_em(self):
        aulas = [{
            'nome': 'Visitante Teste',
            'email': 'visitante@example.com',
            'telefone': '51999990000',
            'tipo': 'visitante',
            'cod_plano_interesse': None,
            'cod_instrutor': 7,
            'data_aula': '2026-12-24',
            'hora_aula': '10:30:00',
            'objetivo': 'Conhecer a academia',
            'observacoes': '',
            'status': 'agendada',
            'criado_em': '2026-12-23T15:00:00+00:00',
        }]
        preparadas, detalhes = (
            academia_servicos._preparar_aulas_experimentais(
                aulas, mapa_instrutores={7: 'Instrutor Teste'}))
        self.assertEqual(preparadas[0]['data_br'], '24/12/2026')
        self.assertEqual(preparadas[0]['hora_curta'], '10:30')
        self.assertEqual(preparadas[0]['nome_instrutor'],
                         'Instrutor Teste')
        # 15:00 UTC = 12:00 em America/Sao_Paulo.
        self.assertEqual(detalhes[0]['criado_em_br'],
                         '23/12/2026 às 12:00')


def _nomes_import_estrela(caminho):
    """Nomes que um ``from .base import *`` traz para o modulo."""
    nomes = set()
    arvore = ast.parse(caminho.read_text(encoding='utf-8'))
    for no in arvore.body:
        if not isinstance(no, ast.ImportFrom):
            continue
        if not any(alias.name == '*' for alias in no.names):
            continue
        pacote = caminho.parent
        for _ in range(no.level - 1):
            pacote = pacote.parent
        alvo = pacote
        if no.module:
            alvo = alvo.joinpath(*no.module.split('.'))
        arquivo = alvo.with_suffix('.py')
        if not arquivo.exists():
            arquivo = alvo / '__init__.py'
        if not arquivo.exists():
            continue
        for filho in ast.parse(
                arquivo.read_text(encoding='utf-8')).body:
            if isinstance(filho, ast.Assign) and any(
                    isinstance(alvo_no, ast.Name)
                    and alvo_no.id == '__all__'
                    for alvo_no in filho.targets):
                nomes.update(
                    elt.value for elt in filho.value.elts
                    if isinstance(elt, ast.Constant))
            elif isinstance(filho, (ast.FunctionDef,
                                    ast.AsyncFunctionDef,
                                    ast.ClassDef)):
                if not filho.name.startswith('_'):
                    nomes.add(filho.name)
            elif isinstance(filho, ast.Import):
                for alias in filho.names:
                    nomes.add((alias.asname
                               or alias.name).split('.')[0])
            elif isinstance(filho, ast.ImportFrom):
                for alias in filho.names:
                    if alias.name != '*':
                        nomes.add(alias.asname or alias.name)
            elif isinstance(filho, ast.Assign):
                for alvo_no in filho.targets:
                    for sub in ast.walk(alvo_no):
                        if (isinstance(sub, ast.Name)
                                and not sub.id.startswith('_')):
                            nomes.add(sub.id)
    return nomes


class NomesIndefinidosGuardaTests(SimpleTestCase):
    def test_nenhum_nome_global_indefinido_no_erp(self):
        raiz = Path(settings.BASE_DIR)
        arquivos = (
            sorted(raiz.glob('aluno/**/*.py'))
            + sorted(raiz.glob('erpway/**/*.py'))
            + [raiz / 'manage.py'])
        problemas = []
        for caminho in arquivos:
            fonte = caminho.read_text(encoding='utf-8')
            topo = symtable.symtable(fonte, str(caminho), 'exec')
            definidos = (
                set(dir(builtins))
                | {'__file__', '__name__', '__doc__',
                   '__package__', '__loader__', '__spec__',
                   '__builtins__', '__cached__'}
                | _nomes_import_estrela(caminho))
            for simbolo in topo.get_symbols():
                if (simbolo.is_assigned() or simbolo.is_imported()
                        or simbolo.is_namespace()):
                    definidos.add(simbolo.get_name())

            def visitar(tabela):
                for simbolo in tabela.get_symbols():
                    if (simbolo.is_referenced()
                            and simbolo.is_global()
                            and simbolo.get_name() not in definidos):
                        problemas.append(
                            f'{caminho.relative_to(raiz)}: '
                            f'{simbolo.get_name()} em '
                            f'{tabela.get_name()}')
                for filha in tabela.get_children():
                    visitar(filha)

            visitar(topo)
        self.assertEqual(problemas, [])
