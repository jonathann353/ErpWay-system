"""Validade de treino e avaliacao fisica: uma regra, todas as telas.

Treino usa ``data_final`` (coluna que ja existia no DDL) como
validade; avaliacao ganha ``validade_ate`` na migration 0011.
Legado sem validade e estado honesto ``sem_validade`` (pendente
definir), nunca vigente por omissao.
"""

from datetime import date, datetime

JANELA_VENCENDO_DIAS = 7


def parse_data(valor):
    if valor is None or valor == '':
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return datetime.strptime(str(valor)[:10], '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def status_validade(valor, hoje=None):
    """Dict com estado, dias restantes e rotulo pronto para tela."""
    validade = parse_data(valor)
    hoje = hoje or date.today()
    if validade is None:
        return {'estado': 'sem_validade', 'validade': None,
                'dias': None, 'rotulo': 'Sem validade definida',
                'classe': 'grey'}
    dias = (validade - hoje).days
    data_br = validade.strftime('%d/%m/%Y')
    if dias < 0:
        estado, classe = 'vencido', 'danger'
        rotulo = f'Venceu em {data_br}'
    elif dias == 0:
        estado, classe = 'vencendo', 'warn'
        rotulo = f'Vence hoje ({data_br})'
    elif dias <= JANELA_VENCENDO_DIAS:
        estado, classe = 'vencendo', 'warn'
        rotulo = f'Vence em {dias} dia(s) ({data_br})'
    else:
        estado, classe = 'vigente', 'ok'
        rotulo = f'Válido até {data_br}'
    return {'estado': estado, 'validade': validade, 'dias': dias,
            'rotulo': rotulo, 'classe': classe}


def _ultimos_por_aluno(linhas, campo_data, campo_validade):
    ultimos = {}
    for linha in linhas or []:
        cod = linha.get('cod_aluno')
        if cod is None:
            continue
        atual = ultimos.get(cod)
        chave = (parse_data(linha.get(campo_data)) or date.min,
                 linha.get('cod_treino') or linha.get('id') or 0)
        if atual is None or chave > atual[0]:
            ultimos[cod] = (chave, linha)
    return [linha for _, linha in ultimos.values()]


def resumo_validade(treinos, avaliacoes, hoje=None):
    """KPI: ultimo treino/avaliacao de cada aluno, por estado.

    Evolucao: alunos com 2+ avaliacoes e variacao media de peso
    entre a ultima e a anterior (historico preservado).
    """
    hoje = hoje or date.today()

    def contar(linhas, campo):
        contagem = {'vigente': 0, 'vencendo': 0, 'vencido': 0,
                    'sem_validade': 0, 'total_alunos': len(linhas)}
        for linha in linhas:
            contagem[status_validade(
                linha.get(campo), hoje)['estado']] += 1
        return contagem

    treinos_atuais = _ultimos_por_aluno(
        treinos, 'data_inicio', 'data_final')
    avaliacoes_atuais = _ultimos_por_aluno(
        avaliacoes, 'data_avaliacao', 'validade_ate')

    por_aluno = {}
    for aval in avaliacoes or []:
        if aval.get('cod_aluno') is not None:
            por_aluno.setdefault(aval['cod_aluno'], []).append(aval)
    com_historico, variacoes = 0, []
    for lista in por_aluno.values():
        if len(lista) < 2:
            continue
        com_historico += 1
        ordenadas = sorted(
            lista,
            key=lambda a: (parse_data(a.get('data_avaliacao'))
                           or date.min, a.get('id') or 0))
        try:
            variacoes.append(
                float(ordenadas[-1]['peso'])
                - float(ordenadas[-2]['peso']))
        except (TypeError, ValueError, KeyError):
            pass
    return {
        'treinos': contar(treinos_atuais, 'data_final'),
        'avaliacoes': contar(avaliacoes_atuais, 'validade_ate'),
        'evolucao': {
            # Historico = 2+ avaliacoes do mesmo aluno; uma so
            # avaliacao e o ponto de partida, ainda sem evolucao.
            'alunos_com_historico': com_historico,
            'alunos_com_avaliacao': len(por_aluno),
            'total_avaliacoes': sum(
                len(lista) for lista in por_aluno.values()),
            'variacao_peso_media': (
                round(sum(variacoes) / len(variacoes), 2)
                if variacoes else None),
        },
    }
