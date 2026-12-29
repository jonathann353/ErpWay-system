"""Servicos de telas da academia: contexto sem request.

Perfil do aluno e dashboard do instrutor montam os mesmos
dados de antes; a view autoriza e renderiza. Erros de
carregamento voltam como lista para a view exibir.
"""

import logging
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from dateutil import parser

from ..core import base, escritas_orm, imagens, leituras_orm, tenant
from ..core.base import (
    _completar, _fallback_aluno, _fallback_treinos_aluno, _foto_url,
    _hoje_sp, _log_erro_consulta, _parse_data, formatar_brl,
    limpar_none, nome_completo, status_bool, status_texto,
)
from ..pagamentos.servicos import (
    consultar_planos_supabase, plano_atual_do_aluno,
)
from ..core.validade import parse_data, resumo_validade, status_validade
from ..treinos.servicos import (
    _catalogo_gifs, _dia_criacao_treino, gif_do_exercicio,
)
from . import onboarding
from .servicos import (
    _preparar_aulas_experimentais, resumo_aulas_experimentais)

logger = logging.getLogger(__name__)

def obter_nome_instrutor(data):
    """Extrai o nome do instrutor, tentando vários formatos conhecidos."""
    try:
        nome = (
            (data.get('instrutor') or {}).get('nome') or
            (data.get('instrutor') or {}).get('nome_instrutor') or
            data.get('instrutor_nome') or
            data.get('nome_instrutor')
        )
        if not nome:
            logger.warning('Nome do instrutor nao encontrado na resposta da API')
            return 'Nome não disponível'
        return nome
    except Exception as e:
        logger.exception('Erro ao obter nome do instrutor')
        return 'Nome não disponível'


def dados_perfil(cod_aluno):
    aluno = {}
    treinos = []
    avaliacoes = []
    ultima_avaliacao = None
    mapa_instrutores = {}
    dia = datetime.now()
    data_formatada = dia.strftime('%d/%m/%Y')
    ano = datetime.now().year

    erros = []

    # Buscas independentes em paralelo pelo ORM; o Supabase
    # direto so entra como fallback sem ORM ou em erro.
    _buscas = base._paralelo(
        aluno=lambda: leituras_orm.aluno_por_id(
            cod_aluno, lambda: _fallback_aluno(cod_aluno)),
        instrutores=lambda: leituras_orm.instrutores(
            lambda: base._fallback_linhas('instrutor')),
        treinos=lambda: leituras_orm.treinos_do_aluno_com_exercicios(
            cod_aluno, lambda: _fallback_treinos_aluno(cod_aluno)),
        avaliacoes=lambda: leituras_orm.avaliacoes_do_aluno(
            cod_aluno,
            lambda: base._fallback_linhas(
                'avaliacao_fisica', {'cod_aluno': cod_aluno},
                ordem=('data_avaliacao', True))),
        pagamentos=lambda: leituras_orm.pagamentos_do_aluno(
            cod_aluno,
            lambda: base.supabase.table('pagamentos').select("*")
            .eq("aluno", cod_aluno).order("criado_em", desc=True)
            .execute().data or []),
        plano=lambda: plano_atual_do_aluno(cod_aluno),
        catalogo=_catalogo_gifs,
    )

    try:
        if isinstance(_buscas['aluno'], Exception):
            raise _buscas['aluno']
        aluno = _buscas['aluno'] or {}
    except Exception as e:
        _log_erro_consulta(f'Erro ao buscar aluno {cod_aluno}', e)
        erros.append('Nao foi possivel carregar os dados do aluno agora.')

    try:
        if isinstance(_buscas['instrutores'], Exception):
            raise _buscas['instrutores']
        mapa_instrutores = {
            int(instrutor.get('cod_instrutor')): nome_completo(instrutor.get('nome'), instrutor.get('sobrenome'))
            for instrutor in (_buscas['instrutores'] or [])
            if isinstance(instrutor, dict)
            and instrutor.get('cod_instrutor') is not None
        }
    except Exception as e:
        _log_erro_consulta('Erro ao buscar instrutores', e)
        erros.append('Nao foi possivel carregar os instrutores agora.')

    cod_instrutor = None  # Define fora do if para evitar UnboundLocalError

    if aluno:
        # Completa campos e mapeia nomes
        # que a tela le (cpf, foto_url, data_cadastro, documento Pix).
        # aluno_por_id ja le a linha inteira da tabela; reler a
        # mesma linha so para completar campos duplicava uma
        # consulta (e uma conexao) a cada abertura de tela.
        linha_aluno = aluno
        _completar(aluno, linha_aluno, ('documento', 'foto', 'foto_url', 'data_cadastro',
                                        'criado_em', 'created_at', 'Cod_plano', 'status'))
        # Cod_plano da tabela manda sobre qualquer valor antigo.
        if linha_aluno.get('Cod_plano') not in (None, ''):
            aluno['Cod_plano'] = linha_aluno.get('Cod_plano')
        aluno['status'] = status_texto(aluno.get('status'))
        aluno['documento'] = limpar_none(aluno.get('documento') or aluno.get('cpf'))
        aluno['cpf'] = aluno['documento']
        digitos_doc = re.sub(r'\D', '', aluno['documento'])
        aluno['identificationType'] = 'CNPJ' if len(digitos_doc) == 14 else 'CPF'
        aluno['foto_url'] = _foto_url(aluno)
        _mapa_fotos = imagens.aplicar_fotos(
            [aluno], 'aluno',
            aluno.get('academia_id') or tenant.academia_id(),
            'cod_aluno')
        cadastro = aluno.get('data_cadastro') or aluno.get('criado_em') or aluno.get('created_at')
        try:
            aluno['data_cadastro'] = parser.parse(str(cadastro)).strftime('%d/%m/%Y') if cadastro else ''
        except Exception:
            aluno['data_cadastro'] = limpar_none(cadastro)

        # Captura e força o tipo inteiro
        cod_instrutor_raw = aluno.get('Cod_instrutor') or aluno.get('cod_instrutor')
        try:
            cod_instrutor = int(cod_instrutor_raw) if cod_instrutor_raw else None
        except (ValueError, TypeError):
            cod_instrutor = None

        # Usa mapa_instrutores com int nas chaves
        aluno['nome_instrutor'] = mapa_instrutores.get(cod_instrutor, 'Não atribuído')
        aluno['foto_instrutor_url'] = _mapa_fotos.get(
            ('instrutor', cod_instrutor), '') if cod_instrutor else ''
        aluno['nome_completo'] = nome_completo(
            aluno.get('nome'), aluno.get('sobrenome'))

    # 🔍 Buscar treinos e exercícios
        try:
            if isinstance(_buscas['treinos'], Exception):
                raise _buscas['treinos']
            dados_treinos = _buscas['treinos'] or []
            if True:
                if isinstance(dados_treinos, list):
                    for item in dados_treinos:
                        treino_data = item.get('treino', {})

                        # Conversão segura das datas
                        data_inicio = treino_data.get('data_inicio')
                        data_final = treino_data.get('data_final')

                        try:
                            data_inicio = datetime.strptime(data_inicio, '%Y-%m-%d').date() if data_inicio else None
                        except Exception:
                            data_inicio = None

                        try:
                            data_final = datetime.strptime(data_final, '%Y-%m-%d').date() if data_final else None
                        except Exception:
                            data_final = None

                        treino = {
                            'validade_status': status_validade(data_final),
                            'cod_treino': treino_data.get('cod_treino'),
                            'tipo_treino': treino_data.get('tipo_treino'),
                            'objetivo': treino_data.get('objetivo'),
                            'observacoes': treino_data.get('observacoes'),
                            'data_inicio': data_inicio,
                            'data_final': data_final,
                            'conclusao': status_bool(treino_data.get('conclusao', treino_data.get('treino_concluido'))) is True,
                            'exercicios': []
                        }

                        exercicios = treino_data.get('exercicios', [])
                        for ex in exercicios:
                            # A tabela exercicio usa 'exercicio' e
                            # 'repeticao'; aceita tambem os nomes antigos.
                            nome_ex = (ex.get('exercicio') or ex.get('nome_exercicio')
                                       or ex.get('nome') or '')
                            if str(nome_ex).strip().lower() in ('none', 'null'):
                                nome_ex = ''
                            gif_url = ex.get('gif_url') or ex.get('gif') or ex.get('url_gif') or ex.get('imagem') or ''
                            gif_instrucao = ''
                            if not gif_url and nome_ex:
                                gif_url, gif_instrucao = gif_do_exercicio(nome_ex)
                            treino['exercicios'].append({
                                'cod_exercicio': ex.get('cod_exercicio'),
                                'nome_exercicio': nome_ex,
                                'serie': ex.get('serie'),
                                'repeticoes': ex.get('repeticao', ex.get('repeticoes')),
                                'carga': ex.get('carga'),
                                'intervalo': ex.get('intervalo'),
                                'observacao': limpar_none(ex.get('observacao') or ex.get('observacoes')),
                                'concluido': status_bool(ex.get('concluido')) is True,
                                'gif_url': gif_url,
                                'gif_instrucao': gif_instrucao
                            })

                        # conclusao real vem dos exercicios: true so com
                        # todos feitos; NULL/divergente sincroniza na tabela.
                        if treino['exercicios']:
                            conclusao_real = all(e['concluido'] for e in treino['exercicios'])
                            gravada = status_bool(treino_data.get('conclusao', treino_data.get('treino_concluido')))
                            treino['conclusao'] = conclusao_real
                            if gravada is not conclusao_real and treino['cod_treino'] is not None:
                                try:
                                    escritas_orm.sincronizar_conclusao_treino(
                                        treino['cod_treino'], cod_aluno,
                                        conclusao_real,
                                        lambda: tenant.filtrar_query_supabase(
                                            base.supabase.table('treino')
                                            .update({'conclusao': conclusao_real})
                                            .eq('cod_treino', treino['cod_treino'])
                                            .eq('cod_aluno', cod_aluno),
                                            coluna_existe=leituras_orm.coluna_tenant_existe())
                                        .execute())
                                except Exception:
                                    logger.exception('Erro ao sincronizar conclusao do treino %s', treino['cod_treino'])
                        treinos.append(treino)
        except Exception as e:
            _log_erro_consulta(f'Erro ao buscar treinos do aluno {cod_aluno}', e)
            erros.append('Nao foi possivel carregar os treinos agora.')

    try:
        if isinstance(_buscas['avaliacoes'], Exception):
            raise _buscas['avaliacoes']
        lista_avaliacoes = _buscas['avaliacoes'] or []
        if True:
            for item in lista_avaliacoes:
                item = dict(item)
                item['validade_status'] = status_validade(
                    item.get('validade_ate'))
                if item.get('validade_ate'):
                    item['validade_ate'] = parse_data(
                        item['validade_ate'])
                avaliacao = SimpleNamespace(**item)
                if hasattr(avaliacao, 'data_avaliacao') and isinstance(avaliacao.data_avaliacao, str):
                    try:
                        avaliacao.data_avaliacao = datetime.strptime(avaliacao.data_avaliacao, '%Y-%m-%d').date()
                    except ValueError:
                        pass
                avaliacoes.append(avaliacao)

            avaliacoes = sorted(avaliacoes, key=lambda x: x.data_avaliacao, reverse=True)
            ultima_avaliacao = avaliacoes[0] if avaliacoes else None
    except Exception as e:
        _log_erro_consulta(f'Erro ao buscar avaliacoes do aluno {cod_aluno}', e)
        erros.append('Nao foi possivel carregar as avaliacoes agora.')

    # 🔥 Buscar pagamentos no Supabase
    try:
        pagamentos_resp = _buscas['pagamentos']
        if isinstance(pagamentos_resp, Exception):
            raise pagamentos_resp
        pagamentos = pagamentos_resp or []

        for pag in pagamentos:
            pag['valor_fmt'] = formatar_brl(pag.get('valor'))
            if 'criado_em' in pag and pag['criado_em']:
                pag['criado_em'] = parser.parse(pag['criado_em'])
    except Exception as e:
        logger.exception('Erro ao buscar pagamentos do aluno %s', cod_aluno)
        erros.append('Nao foi possivel carregar os pagamentos agora.')
        pagamentos = []

    # 🔍 Pega o último pagamento (se tiver)
    ultimo_pagamento = pagamentos[0] if pagamentos else None
    pix_pendente = next((pg for pg in pagamentos if str(pg.get('status') or '').lower() in ('pending','in_process') and pg.get('mp_payment_id')), None)

    # 🔥 Calcular progresso (peso e IMC)
    peso_diferenca = None
    peso_percentual = None
    imc_diferenca = None
    imc_percentual = None

    if len(avaliacoes) >= 2:
        atual = avaliacoes[0]
        anterior = avaliacoes[1]

        try:
            peso_diferenca = round(atual.peso - anterior.peso, 2)
            peso_percentual = round((peso_diferenca / anterior.peso) * 100, 2)

            imc_diferenca = round(atual.imc - anterior.imc, 2)
            imc_percentual = round((imc_diferenca / anterior.imc) * 100, 2)

        except (TypeError, ZeroDivisionError):
            peso_diferenca = None
            peso_percentual = None
            imc_diferenca = None
            imc_percentual = None

    # Extrair dados para gráfico
    meta = ultima_avaliacao.meta if ultima_avaliacao else None
    labels = [a.data_avaliacao.strftime('%d/%m') for a in avaliacoes if a.data_avaliacao]
    pesos = [a.peso for a in avaliacoes]
    imcs = [a.imc for a in avaliacoes]
    
    # 🔥 Contador decrescente do treino (dias restantes)
    dias_restantes_treino = None

    try:
        treino_ativo = None
        hoje = datetime.now().date()

        for treino in treinos:
            data_final = treino.get('data_final')
            if data_final:
                try:
                    data_final_convertida = datetime.strptime(data_final, '%Y-%m-%d').date()
                    if data_final_convertida >= hoje:
                        treino_ativo = treino
                        break
                except Exception:
                    continue

        if treino_ativo:
            data_final = datetime.strptime(treino_ativo.get('data_final'), '%Y-%m-%d').date()
            dias_restantes_treino = (data_final - hoje).days

    except Exception as e:
        dias_restantes_treino = None

    # 🔥 Treino do dia: o que começa hoje; senão o vigente hoje;
    # senão o mais recente, rotulado honestamente na tela.
    hoje = date.today()
    treino_hoje = None
    treino_hoje_eh_hoje = False
    for treino in treinos:
        if treino.get('data_inicio') == hoje:
            treino_hoje = treino
            treino_hoje_eh_hoje = True
            break
    if treino_hoje is None:
        for treino in treinos:
            inicio, fim = treino.get('data_inicio'), treino.get('data_final')
            if inicio and fim and inicio <= hoje <= fim:
                treino_hoje = treino
                treino_hoje_eh_hoje = True
                break
    if treino_hoje is None and treinos:
        treino_hoje = max(
            treinos,
            key=lambda t: t.get('data_inicio') or date.min)

    # 🔥 Contexto final
    contexto = {
        'cod_aluno': cod_aluno,
        'treinos': treinos,
        'treino_hoje': treino_hoje,
        'treino_hoje_eh_hoje': treino_hoje_eh_hoje,
        'aluno': aluno,
        'data_formatada': data_formatada,
        'ano': ano,
        'avaliacoes': avaliacoes,
        'ultima_avaliacao': ultima_avaliacao,
        'peso_diferenca': peso_diferenca,
        'peso_percentual': peso_percentual,
        'imc_diferenca': imc_diferenca,
        'imc_percentual': imc_percentual,
        'grafico_labels': labels,
        'grafico_pesos': pesos,
        'grafico_imcs': imcs,
        'meta_peso': meta,

        # 🔥 Pagamentos
        'pagamentos': pagamentos,
        'pix_pendente': pix_pendente,
        # O modal do QR nasce vazio: preencher com o ultimo pagamento
        # fazia um Pix antigo (valor/plano anteriores) parecer o novo,
        # inclusive junto da mensagem de erro de uma geracao que falhou.
        'qr_code': None,
        'qr_code_base64': None,
        'status': ultimo_pagamento.get('status') if ultimo_pagamento else None,
        'valor': None,
        # Plano vigente direto do banco, nao o valor do ultimo pagamento.
        **(_buscas['plano'] if not isinstance(_buscas['plano'], Exception) else {}),

        # 🔥 Dias restantes do treino
        'dias_restantes_treino': dias_restantes_treino,
    }

    return erros, contexto


def _resumo_pendencias_treino(alunos, treinos, hoje):
    """Treino atual dos alunos ativos, sem duplicar KPI.

    A descricao mora no card Treinos cadastrados: sem treino,
    vencido e sem validade sao pendencia; vigente e vencendo
    seguem cobertos pelo treino atual.
    """
    ultimo = {}
    for treino in treinos or []:
        if treino.get('cod_aluno') is None:
            continue
        cod = str(treino.get('cod_aluno'))
        chave = (_parse_data(treino.get('data_inicio')) or date.min,
                 treino.get('cod_treino') or 0)
        if cod not in ultimo or chave > ultimo[cod][0]:
            ultimo[cod] = (chave, treino)
    resumo = {'sem_treino': 0, 'vencido': 0,
              'sem_validade': 0, 'vigente': 0, 'vencendo': 0}
    for aluno in alunos or []:
        if aluno.get('status') != 'Ativo':
            continue
        atual = ultimo.get(str(aluno.get('cod_aluno')))
        if atual is None:
            resumo['sem_treino'] += 1
            continue
        estado = status_validade(
            atual[1].get('data_final'), hoje)['estado']
        resumo[estado if estado in resumo else 'sem_validade'] += 1
    resumo['pendentes'] = (
        resumo['sem_treino'] + resumo['vencido']
        + resumo['sem_validade'])
    return resumo


def dados_dashboard_instrutor(cod_instrutor, nome_reserva="",
                              academia_id=None):
    dia = _hoje_sp().strftime('%d/%m/%Y')
    hoje = _hoje_sp()


    def _treinos_instrutor_fallback():
        for colunas in (
                'cod_treino, tipo_treino, data_inicio, cod_aluno, criado_em',
                'cod_treino, tipo_treino, data_inicio, cod_aluno'):
            try:
                resp = base.supabase.table('treino').select(colunas) \
                    .eq('cod_instrutor', cod_instrutor) \
                    .order('data_inicio', desc=True).execute()
                if getattr(resp, 'error', None):
                    raise RuntimeError(str(resp.error))
                return resp.data or []
            except Exception:
                continue
        return []

    def _treinos_instrutor():
        linhas = leituras_orm.treinos_do_instrutor(
            cod_instrutor, _treinos_instrutor_fallback)
        fonte = ('criado_em' if any(t.get('criado_em') for t in linhas)
                 else 'data_inicio')
        return linhas, fonte

    def _avaliacoes_instrutor():
        return leituras_orm.avaliacoes_do_instrutor(
            cod_instrutor,
            lambda: base.supabase.table('avaliacao_fisica')
            .select('*')
            .eq('cod_instrutor', cod_instrutor)
            .order('data_avaliacao', desc=True).execute().data or [])

    # Buscas independentes em paralelo. O nome do instrutor vem da
    # tabela (1 linha), nao mais da lista inteira de instrutores.
    _buscas = base._paralelo(
        alunos=lambda: leituras_orm.alunos_do_instrutor(
            cod_instrutor,
            lambda: base._fallback_linhas(
                'aluno', {'Cod_instrutor': cod_instrutor})),
        instrutor=lambda: base._linhas_supabase('instrutor', 'cod_instrutor', [cod_instrutor]),
        treinos=_treinos_instrutor,
        avaliacoes=_avaliacoes_instrutor,
        agenda=lambda: leituras_orm.aulas_experimentais(
            lambda: base.supabase.table('aulas_experimentais').select('*')
            .eq('cod_instrutor', cod_instrutor)
            .order('data_aula', desc=False).order('hora_aula', desc=False)
            .limit(1000).execute().data or [],
            cod_instrutor=cod_instrutor, limite=1000),
        planos=consultar_planos_supabase,
    )

    try:
        if isinstance(_buscas['alunos'], Exception):
            raise _buscas['alunos']
        alunos = _buscas['alunos'] or []
    except Exception as e:
        _log_erro_consulta(f'Erro ao buscar alunos do instrutor {cod_instrutor}', e)
        return {
            'cod_instrutor': cod_instrutor,
            'instrutor_nome': limpar_none(nome_reserva) or 'Nome não disponível',
            'alunos': [], 'dia': dia, 'year': datetime.now().year,
            'treino_count': 0, 'avaliacao_count': 0,
            'ultimos_treinos': [], 'ultimas_avaliacoes': [],
            'avaliacao_base_por_aluno': {},
            'mapa_alunos': {}, 'alunos_ids': [], 'avaliacoes_mes': 0,
            'alunos_ativos': 0, 'alunos_inativos': 0,
            'treinos_semana_labels': [], 'treinos_semana_valores': [],
            'treinos_semana_fonte': 'data_inicio',
            'hoje_iso': hoje.isoformat(),
            'aulas_experimentais': [], 'aulas_experimentais_detalhes': [],
            'agenda_disponivel': False,
            'kpi_validade': resumo_validade([], []),
            'kpi_aulas': resumo_aulas_experimentais([]),
            'pendencias_treino': _resumo_pendencias_treino([], [], hoje),
            'kpi_conferencia': onboarding.resumo_conferencia_instrutor(academia_id, []),
            'error': 'Erro ao carregar seus alunos agora.',
        }

    # Completar status/foto/contato e validade do treino atual.
    # Documento nao entra na tela do instrutor (minimizacao LGPD).
    ids_alunos = [a.get('cod_aluno') for a in alunos if a.get('cod_aluno') is not None]
    def _ultimos_por_aluno():
        if not ids_alunos:
            return {}
        linhas = leituras_orm.ultimos_treinos_dos_alunos(
            ids_alunos,
            lambda: base.supabase.table('treino')
            .select('*')
            .in_('cod_aluno', ids_alunos)
            .order('data_inicio', desc=True).execute().data or [])
        mapa = {}
        for linha in linhas:
            cod = linha.get('cod_aluno')
            if cod not in mapa:
                # Regra unica: nao e 'ultimo treino' solto; e o
                # treino atual (mais recente) com validade e
                # proxima acao, coerente com KPI/notificacao.
                tipo = limpar_none(linha.get('tipo_treino')) or 'Treino'
                estado = status_validade(linha.get('data_final'), hoje)
                validade = estado.get('validade')
                data_br = validade.strftime('%d/%m/%Y') if validade else ''
                if estado['estado'] == 'vencido':
                    rotulo = f"{tipo} vencido em {data_br} · renovar"
                elif estado['estado'] == 'vencendo':
                    rotulo = f"{tipo} vence em {data_br} · renovar"
                elif estado['estado'] == 'vigente':
                    rotulo = f"{tipo} vigente até {data_br}"
                else:
                    rotulo = f"{tipo} sem validade definida · definir"
                mapa[cod] = rotulo
        return mapa
    def _primeiras_avaliacoes():
        if not ids_alunos:
            return []
        return leituras_orm.primeiras_avaliacoes_dos_alunos(
            ids_alunos,
            lambda: base.supabase.table('avaliacao_fisica')
            .select('id, cod_aluno, data_avaliacao, altura, meta, '
                    'observacoes')
            .in_('cod_aluno', ids_alunos)
            .order('data_avaliacao', desc=False)
            .order('id', desc=False).execute().data or [])

    _extras = base._paralelo(
        linhas=lambda: base._linhas_supabase('aluno', 'cod_aluno', ids_alunos),
        ultimos=_ultimos_por_aluno,
        primeiras_avaliacoes=_primeiras_avaliacoes,
    )
    linhas_aluno = _extras['linhas'] if not isinstance(_extras['linhas'], Exception) else {}
    ultimo_treino_por_aluno = _extras['ultimos'] if not isinstance(_extras['ultimos'], Exception) else {}
    # Base da proxima avaliacao: altura/meta/observacoes da
    # PRIMEIRA avaliacao do aluno (altura fixa; meta e
    # observacoes so pre-preenchidas e editaveis no modal).
    avaliacao_base_por_aluno = {}
    _primeiras = _extras.get('primeiras_avaliacoes')
    if not isinstance(_primeiras, Exception):
        for _linha in _primeiras or []:
            _cod = _linha.get('cod_aluno')
            if _cod is None or str(_cod) in avaliacao_base_por_aluno:
                continue
            def _num(_valor):
                try:
                    return float(_valor) if _valor is not None else None
                except (TypeError, ValueError):
                    return None
            avaliacao_base_por_aluno[str(_cod)] = {
                'altura': _num(_linha.get('altura')),
                'meta': _num(_linha.get('meta')),
                'observacoes': limpar_none(
                    _linha.get('observacoes')) or '',
            }
    for aluno in alunos:
        _completar(aluno, linhas_aluno.get(aluno.get('cod_aluno')),
                   ('status', 'foto', 'foto_url', 'email', 'telefone'))
        aluno['status'] = status_texto(aluno.get('status'))
        aluno.pop('documento', None)
        aluno.pop('cpf', None)
        aluno['foto_url'] = _foto_url(aluno)
        aluno['treino_validade'] = ultimo_treino_por_aluno.get(
            aluno.get('cod_aluno'), 'Sem treino · montar treino')
        aluno['nome_completo'] = nome_completo(
            aluno.get('nome'), aluno.get('sobrenome'))
    _mapa_fotos = imagens.aplicar_fotos(
        alunos, 'aluno', academia_id or tenant.academia_id(),
        'cod_aluno')

    mapa_alunos = {a['cod_aluno']: a.get('nome_completo') or a['nome'] for a in alunos if a.get('cod_aluno') is not None}
    linha_instrutor = {}
    if not isinstance(_buscas['instrutor'], Exception):
        linha_instrutor = (_buscas['instrutor'] or {}).get(cod_instrutor) or \
            (_buscas['instrutor'] or {}).get(str(cod_instrutor)) or {}
    instrutor_nome = (nome_completo(linha_instrutor.get('nome'), linha_instrutor.get('sobrenome'))
                      or limpar_none(nome_reserva)
                      or 'Nome não disponível')

    treinos_todos, fonte_semana = (_buscas['treinos']
        if not isinstance(_buscas['treinos'], Exception) else ([], 'data_inicio'))
    avaliacoes_todas = (_buscas['avaliacoes']
        if not isinstance(_buscas['avaliacoes'], Exception) else [])

    inicio_semana = hoje - timedelta(days=6)
    por_dia = {}
    for treino in treinos_todos:
        dia_treino = _dia_criacao_treino(treino)
        if dia_treino and inicio_semana <= dia_treino <= hoje:
            por_dia[dia_treino] = por_dia.get(dia_treino, 0) + 1
    labels, valores = [], []
    for i in range(6, -1, -1):
        dia_ref = hoje - timedelta(days=i)
        labels.append(dia_ref.strftime('%d/%m'))
        valores.append(por_dia.get(dia_ref, 0))

    inicio_mes = hoje.replace(day=1)
    avaliacoes_mes = sum(
        1 for a in avaliacoes_todas
        if (_parse_data(a.get('data_avaliacao')) or date.min) >= inicio_mes)

    # Agenda do proprio instrutor: so as aulas dele (eq cod_instrutor).
    aulas_experimentais = []
    agenda_disponivel = True
    try:
        resp_agenda = _buscas['agenda']
        if isinstance(resp_agenda, Exception):
            raise resp_agenda
        aulas_experimentais = resp_agenda or []
    except Exception:
        agenda_disponivel = False
        aulas_experimentais = []
    planos_agenda = _buscas['planos'] if not isinstance(_buscas.get('planos'), Exception) else []
    kpi_aulas = resumo_aulas_experimentais(aulas_experimentais)
    # Pendencia de treino (sem financeiro) descrita no card
    # Treinos cadastrados, sem KPI duplicado. Mensalidade/
    # pagamento nao entra na tela nem nos dados do instrutor;
    # inativos ficam so no grafico de status.
    pendencias_treino = _resumo_pendencias_treino(
        alunos, treinos_todos, hoje)
    kpi_conferencia = onboarding.resumo_conferencia_instrutor(
        academia_id, ids_alunos)
    aulas_experimentais, aulas_detalhes = _preparar_aulas_experimentais(
        aulas_experimentais, {cod_instrutor: instrutor_nome},
        planos_agenda, papel='instrutor')

    context = {
        'cod_instrutor': cod_instrutor,
        'instrutor_nome': instrutor_nome,
        'instrutor_foto_url': _mapa_fotos.get(
            ('instrutor', cod_instrutor), ''),
        'alunos': alunos,
        'dia': dia,
        'year': datetime.now().year,
        'treino_count': len(treinos_todos),
        'avaliacao_count': len(avaliacoes_todas),
        'avaliacoes_mes': avaliacoes_mes,
        'alunos_ativos': sum(1 for a in alunos if a.get('status') == 'Ativo'),
        'alunos_inativos': sum(1 for a in alunos if a.get('status') == 'Inativo'),
        'treinos_semana_labels': labels,
        'treinos_semana_valores': valores,
        'treinos_semana_fonte': fonte_semana,
        'hoje_iso': hoje.isoformat(),
        'ultimos_treinos': treinos_todos[:5],
        'ultimas_avaliacoes': avaliacoes_todas[:5],
        'avaliacao_base_por_aluno': avaliacao_base_por_aluno,
        'mapa_alunos': mapa_alunos,
        'alunos_ids': list(mapa_alunos.keys()),
        'aulas_experimentais': aulas_experimentais,
        'aulas_experimentais_detalhes': aulas_detalhes,
        'agenda_disponivel': agenda_disponivel,
        'kpi_validade': resumo_validade(treinos_todos, avaliacoes_todas),
        'kpi_aulas': kpi_aulas,
        'pendencias_treino': pendencias_treino,
        'kpi_conferencia': kpi_conferencia,
    }
    return context
