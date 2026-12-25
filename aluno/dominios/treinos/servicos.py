"""Servicos de treinos: treino, exercicio, avaliacao e catalogo.

Sem request/template (Fase 3): view autoriza e traduz
Resultado/ErroDominio. Exercicio concluido pelo aluno e
definitivo; instrutor so mexe nos alunos dele (vinculo
conferido pela funcao explicita que a view passa).
"""

import json
import logging
import math
import re
import time
import unicodedata
from datetime import datetime, timedelta
from types import SimpleNamespace

import requests
from django.db import IntegrityError

from ..core import base, escritas_orm, leituras_orm, tenant
from ..core.base import (
    FUSO_SP, _fallback_treinos_aluno, _hoje_sp,
    _log_erro_consulta, _parse_data, nome_completo, status_bool,
)
from ..core.servicos import ErroDominio, Resultado
from ..core.validade import parse_data, status_validade

logger = logging.getLogger(__name__)



def _notificar(contexto, destinatarios, *args, **kwargs):
    if contexto.notificar is not None:
        contexto.notificar(destinatarios, *args, **kwargs)



CATALOGO_GIF_BASE = 'https://raw.githubusercontent.com/jonathann353/way-exercicios-catalogo/main/'


_catalogo_gif_cache = {'quando': 0, 'itens': [], 'tentativa': 0}


_gif_memo = {}


def _dia_criacao_treino(treino):
    """Dia do treino no grafico, no fuso de Sao Paulo.

    Prefere criado_em/created_at quando a tabela tem; sem carimbo de
    criacao, usa data_inicio. No schema atual de public.treino nao ha
    criado_em, portanto data_inicio e a unica data disponivel e um
    treino criado hoje com inicio em outro dia nao aparece em hoje.
    """
    for campo in ('criado_em', 'created_at'):
        dia = _parse_data(treino.get(campo))
        if dia:
            return dia
    return _parse_data(treino.get('data_inicio'))


def _treinos_semana(cod_instrutor, hoje):
    """Treinos do instrutor por dia nos ultimos 7 dias.

    Retorna tambem a fonte usada, para a tela rotular o grafico com
    honestidade: 'criado_em' quando a coluna existe, 'data_inicio'
    enquanto o schema nao tem carimbo de criacao. Nao filtra por
    data_final nem conclusao: todo treino do instrutor conta.
    """
    inicio = hoje - timedelta(days=6)
    try:
        cod_instrutor = int(cod_instrutor)
    except (TypeError, ValueError):
        pass
    def _treinos_semana_fallback():
        # criado_em pode nao existir em banco antigo; nesse caso o
        # select falha e caimos para data_inicio, sem quebrar.
        for colunas in ('cod_treino, data_inicio, criado_em, academia_id',
                        'cod_treino, data_inicio, criado_em',
                        'cod_treino, data_inicio'):
            try:
                resp = base.supabase.table('treino').select(colunas) \
                    .eq('cod_instrutor', cod_instrutor).execute()
                if getattr(resp, 'error', None):
                    raise RuntimeError(str(resp.error))
                return resp.data or []
            except Exception:
                continue
        return []

    try:
        linhas = leituras_orm.treinos_do_instrutor(
            cod_instrutor, _treinos_semana_fallback)
    except Exception:
        linhas = []
    fonte = ('criado_em' if any(t.get('criado_em') for t in linhas)
             else 'data_inicio')
    por_dia = {}
    for treino in linhas or []:
        dia = _dia_criacao_treino(treino)
        if dia and inicio <= dia <= hoje:
            por_dia[dia] = por_dia.get(dia, 0) + 1
    labels, valores = [], []
    for i in range(6, -1, -1):
        dia_ref = hoje - timedelta(days=i)
        labels.append(dia_ref.strftime('%d/%m'))
        valores.append(por_dia.get(dia_ref, 0))
    return labels, valores, fonte


def _norm_exercicio(texto):
    texto = unicodedata.normalize('NFD', str(texto or '').lower())
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', ' ', texto)).strip()


def _tokens_exercicio(texto):
    stop = {'de','da','do','das','dos','com','sem','na','no','nas','nos','em','e','a','o','barra','halteres','haltere','polia','cabo','maquina','banco','smith','guiado'}
    tokens = []
    for palavra in _norm_exercicio(texto).split():
        if len(palavra) > 3 and palavra.endswith('s'):
            palavra = palavra[:-1]
        if len(palavra) > 1 and palavra not in stop:
            tokens.append(palavra)
    return tokens


def _catalogo_gifs():
    agora = time.time()
    if _catalogo_gif_cache['itens'] and agora - _catalogo_gif_cache['quando'] < 600:
        return _catalogo_gif_cache['itens']
    # Cache negativo: se a busca falhou ha pouco, nao repetir a cada
    # exercicio da pagina (era um timeout por exercicio).
    if agora - _catalogo_gif_cache['tentativa'] < 60:
        return _catalogo_gif_cache['itens']
    _catalogo_gif_cache['tentativa'] = agora
    try:
        resp = requests.get(CATALOGO_GIF_BASE + 'catalogo.json', timeout=(3.05, 5))
        resp.raise_for_status()
        dados = resp.json()
        itens = dados if isinstance(dados, list) else dados.get('exercicios', [])
        itens = [i for i in itens if isinstance(i, dict) and i.get('nome') and i.get('gif')]
        if itens:
            _catalogo_gif_cache.update(quando=agora, itens=itens)
        return itens
    except Exception:
        logger.exception('Falha ao buscar catalogo de GIFs')
        return _catalogo_gif_cache['itens']


def gif_do_exercicio(nome):
    """Resolve GIF/instrucao do catalogo Way no servidor, pelo nome."""
    chave = _norm_exercicio(nome)
    if chave in _gif_memo:
        return _gif_memo[chave]
    resultado = _gif_do_exercicio_sem_memo(nome)
    if len(_gif_memo) < 500:
        _gif_memo[chave] = resultado
    return resultado


def _gif_do_exercicio_sem_memo(nome):
    alvo = _tokens_exercicio(nome)
    if not alvo:
        return '', ''
    discriminantes = {'reto','inclinado','declinado','sentado','deitado','frontal','lateral','curvada','curvado','alternada','alternado','unilateral','bilateral','livre','guiado'}
    ranking = []
    for item in _catalogo_gifs():
        tokens = _tokens_exercicio(item.get('nome', '') + ' ' + str(item.get('slug', '')).replace('-', ' '))
        if not tokens:
            continue
        if any(d in alvo and d not in tokens for d in discriminantes):
            continue
        inter = len([w for w in alvo if w in tokens])
        if not inter:
            continue
        score = (inter / min(len(alvo), len(tokens))) * 0.7 + (inter / (len(alvo) + len(tokens) - inter)) * 0.3
        if _norm_exercicio(nome) == _norm_exercicio(item.get('nome')):
            score = 1
        ranking.append((score, item))
    ranking.sort(key=lambda x: x[0], reverse=True)
    if ranking and ranking[0][0] >= 0.55 and (len(ranking) == 1 or ranking[0][0] - ranking[1][0] >= 0.08):
        item = ranking[0][1]
        return CATALOGO_GIF_BASE + item['gif'].lstrip('/'), item.get('instrucoes') or ''
    return '', ''


def _sincronizar_conclusao_treino(cod_aluno, cod_exercicio, status):
    """Grava treino.conclusao conforme os exercicios do treino.

    Marcar um exercicio nao conclui o treino sozinho: conclusao vira
    True apenas quando todos os exercicios daquele treino estao
    feitos, e volta a False se algum for desmarcado. Retorna o valor
    gravado, ou None se nao foi possivel sincronizar.
    """
    try:
        linha_ex = leituras_orm.exercicio_por_id(
            cod_exercicio,
            lambda: (base.supabase.table('exercicio')
                     .select('*')
                     .eq('cod_exercicio', cod_exercicio)
                     .execute().data or [{}])[0] or {})
        linhas_ex = [linha_ex] if linha_ex else []
        if not linhas_ex:
            return None
        cod_treino = linha_ex.get('cod_treino')
        if cod_treino is None:
            return None

        exercicios = leituras_orm.exercicios_do_treino(
            cod_treino,
            lambda: base.supabase.table('exercicio')
            .select('*')
            .eq('cod_treino', cod_treino).execute().data or [])
        if not exercicios:
            exercicios = linhas_ex

        # A API acabou de gravar este exercicio; usa o status pedido
        # para ele, sem depender de releitura imediata do banco.
        estados = []
        viu_atual = False
        for ex in exercicios:
            if str(ex.get('cod_exercicio')) == str(cod_exercicio):
                estados.append(bool(status))
                viu_atual = True
            else:
                estados.append(status_bool(ex.get('concluido')) is True)
        if not viu_atual:
            estados.append(bool(status))

        conclusao = bool(estados) and all(estados)
        escritas_orm.sincronizar_conclusao_treino(
            cod_treino, cod_aluno, conclusao,
            lambda: tenant.filtrar_query_supabase(
                base.supabase.table('treino')
                .update({'conclusao': conclusao})
                .eq('cod_treino', cod_treino)
                .eq('cod_aluno', cod_aluno),
                coluna_existe=leituras_orm.coluna_tenant_existe())
            .execute())
        return conclusao
    except Exception:
        logger.exception('Erro ao sincronizar conclusao do treino do exercicio %s', cod_exercicio)
        return None


def _enriquecer_gifs(data):
    """GIF/instrucao do catalogo em cada exercicio, como no aluno.

    Copia os dicts: a leitura pode vir de cache e o enriquecimento
    nao pode vazar para a proxima chamada. Sem GIF no catalogo,
    gif_url fica vazio e a tela mostra o fallback "GIF em breve".
    """
    resultado = []
    for item in data or []:
        if not isinstance(item, dict):
            resultado.append(item)
            continue
        treino = dict(item.get('treino') or {})
        exercicios = []
        for ex in treino.get('exercicios') or []:
            if not isinstance(ex, dict):
                exercicios.append(ex)
                continue
            ex = dict(ex)
            nome = (ex.get('exercicio') or ex.get('nome_exercicio')
                    or ex.get('nome') or '')
            if str(nome).strip().lower() in ('none', 'null'):
                nome = ''
            gif_url = (ex.get('gif_url') or ex.get('gif')
                       or ex.get('url_gif') or ex.get('imagem') or '')
            gif_instrucao = ex.get('gif_instrucao') or ''
            if not gif_url and nome:
                gif_url, gif_instrucao = gif_do_exercicio(nome)
            ex['gif_url'] = gif_url or ''
            ex['gif_instrucao'] = gif_instrucao or ''
            exercicios.append(ex)
        treino['exercicios'] = exercicios
        novo = dict(item)
        novo['treino'] = treino
        resultado.append(novo)
    return resultado


def treinos_do_aluno(cod_aluno):

    try:
        data = leituras_orm.treinos_do_aluno_com_exercicios(
            cod_aluno, lambda: _fallback_treinos_aluno(cod_aluno))
        return _enriquecer_gifs(data)
    except Exception as erro:
        _log_erro_consulta(f'Erro ao consultar treinos do aluno {cod_aluno}', erro)
        raise ErroDominio("Erro ao consultar treinos.", dados={"erro": "Não foi possível consultar os treinos agora."})


def marcar_exercicio(contexto, cod_exercicio, cod_aluno, status):

    contexto.exigir_escrita()
    if True:

        # Exercicio concluido pelo aluno e definitivo: nao desmarca.
        if not status:
            try:
                linha_atual = leituras_orm.exercicio_por_id(
                    cod_exercicio,
                    lambda: (base.supabase.table('exercicio')
                             .select('*')
                             .eq('cod_exercicio', cod_exercicio)
                             .execute().data or [{}])[0] or {})
                linhas_atual = [linha_atual] if linha_atual else []
                if linhas_atual and status_bool(linhas_atual[0].get('concluido')) is True:
                    return Resultado(mensagem='Exercício já concluído. Conclusão não pode ser desmarcada.', dados={'nivel': 'info'})
            except Exception:
                logger.exception('Erro ao conferir conclusao do exercicio %s', cod_exercicio)
            return Resultado(mensagem='Marque o exercício como feito para concluir.', dados={'nivel': 'info'})

        # Aluno so marca exercicio do proprio treino: conhecer o
        # codigo de um exercicio alheio nao basta.
        linha_exercicio = base._linha('exercicio', 'cod_exercicio', cod_exercicio)
        linha_treino = base._linha(
            'treino', 'cod_treino', linha_exercicio.get('cod_treino'))
        if str(linha_treino.get('cod_aluno')) != str(cod_aluno):
            raise ErroDominio('', status=403)
        if status_bool(linha_exercicio.get('concluido')) is True:
            return Resultado(mensagem='Exercício já concluído. Conclusão não pode ser desmarcada.', dados={'nivel': 'info'})

        def fallback_supabase():
            # So liga concluido (definitivo); nunca desmarca.
            resposta = (tenant.filtrar_query_supabase(
                base.supabase.table('exercicio')
                .update({'concluido': True})
                .eq('cod_exercicio', cod_exercicio),
                coluna_existe=leituras_orm.coluna_tenant_existe())
                .execute())
            return len(resposta.data or [])

        try:
            escritas_orm.marcar_exercicio_concluido(
                cod_exercicio, cod_aluno, fallback_supabase)
            conclusao = _sincronizar_conclusao_treino(cod_aluno, cod_exercicio, status)
            linha_aluno = base._linha('aluno', 'cod_aluno', cod_aluno)
            nome_aluno = nome_completo(linha_aluno.get('nome'), linha_aluno.get('sobrenome')) or 'Aluno'
            if conclusao is True:
                _notificar(contexto, [('instrutor', linha_aluno.get('Cod_instrutor'))],
                           'treino_concluido', 'Treino concluído',
                           f"{nome_aluno} concluiu todos os exercícios de um treino.",
                           'aluno', cod_aluno)
            else:
                _notificar(contexto, [('instrutor', linha_aluno.get('Cod_instrutor'))],
                           'exercicio_concluido', 'Exercício concluído',
                           f"{nome_aluno} marcou um exercício como concluído.",
                           'aluno', cod_aluno)
            if conclusao is True:
                return Resultado(mensagem='Exercício feito. Treino concluído!', dados={'nivel': 'success'})
            elif conclusao is False:
                return Resultado(mensagem='Status do exercício atualizado com sucesso!', dados={'nivel': 'success'})
            return Resultado(mensagem='Exercício atualizado, mas não foi possível sincronizar a conclusão do treino.', dados={'nivel': 'warning'})
        except Exception:
            logger.exception('Erro ao atualizar exercicio %s', cod_exercicio)
            return Resultado(mensagem='Nao foi possivel atualizar o exercicio agora. Tente de novo em alguns minutos.', dados={'nivel': 'error'})


def salvar_avaliacao(contexto, cod_instrutor, dados_post,
                     aluno_do_instrutor):

    contexto.exigir_escrita()
    if True:
        try:
            cod_aluno = dados_post.get('cod_aluno')
            data_avaliacao = dados_post.get('data_avaliacao')
            peso = dados_post.get('peso')
            altura = dados_post.get('altura')
            imc = dados_post.get('imc')
            meta = dados_post.get('meta')
            observacoes = dados_post.get('observacoes', '')
            validade = parse_data(dados_post.get('validade_ate'))

            if not (cod_aluno and data_avaliacao and peso and altura and imc):
                raise ErroDominio('Preencha todos os campos obrigatórios.')
            if validade is None:
                raise ErroDominio(
                    'Informe a validade da avaliação (até quando ela '
                    'vale antes da próxima).')
            data_aval = parse_data(data_avaliacao)
            if data_aval is None or validade <= data_aval:
                raise ErroDominio(
                    'A validade da avaliação precisa ser depois da '
                    'data da avaliação.')
            if not leituras_orm.coluna_validade_avaliacao_existe():
                raise ErroDominio(
                    'A validade da avaliação aguarda a migration 0011; '
                    'nada foi salvo. Aplique a migration e tente de novo.')

            if not aluno_do_instrutor(int(cod_aluno)):
                raise ErroDominio('', status=403)

            try:
                avaliacao = {
                    "cod_aluno": int(cod_aluno),
                    "cod_instrutor": int(cod_instrutor),
                    "data_avaliacao": data_avaliacao,
                    "peso": float(peso),
                    "altura": float(altura),
                    "imc": float(imc),
                    # Meta e opcional no formulario: vazia vai como None,
                    # nunca float('') estourando erro cru na tela.
                    "meta": float(meta) if str(meta or '').strip() else None,
                    "observacoes": observacoes,
                    "validade_ate": validade.isoformat(),
                }
            except (TypeError, ValueError):
                raise ErroDominio('Confira os números da avaliação (peso, altura, IMC e meta).')

            if avaliacao["peso"] <= 0 or avaliacao["altura"] <= 0:
                raise ErroDominio('Peso e altura precisam ser maiores que zero.')

            def fallback_supabase(dados):
                dados = {k: v for k, v in dados.items()
                         if k != 'validade_ate' or v}
                resposta = (base.supabase.table('avaliacao_fisica')
                            .insert(dados).execute())
                linhas = resposta.data or []
                return linhas[0].get('id') if linhas else None

            escritas_orm.salvar_avaliacao(avaliacao, fallback_supabase)
            # Aluno e administracao sao avisados; o instrutor ator
            # nao recebe a propria notificacao (gravar() exclui o
            # ator) e ninguem recebe duplicado.
            linha_aluno = base._linha('aluno', 'cod_aluno', int(cod_aluno))
            nome_aluno = nome_completo(
                linha_aluno.get('nome'),
                linha_aluno.get('sobrenome')) or 'um aluno'
            _notificar(
                contexto,
                [('aluno', int(cod_aluno)), ('admin', None)],
                'avaliacao_nova',
                {'aluno': 'Nova avaliação física registrada',
                 'admin': 'Avaliação física registrada'},
                {'aluno': f"Você recebeu uma nova avaliação física "
                          f"do seu instrutor, válida até "
                          f"{validade.strftime('%d/%m/%Y')}. Confira "
                          f"sua evolução no seu perfil.",
                 'admin': f"O instrutor registrou uma nova "
                          f"avaliação física de {nome_aluno}, válida "
                          f"até {validade.strftime('%d/%m/%Y')}."},
                'aluno', int(cod_aluno))
        except ErroDominio:
            raise
        except Exception:
            logger.exception('Erro inesperado ao salvar avaliacao')
            raise ErroDominio('Erro inesperado ao salvar a avaliação. Tente novamente.')
    return Resultado(mensagem='Avaliação salva com sucesso!')


def avaliacoes_do_aluno(cod_aluno):

    try:
        lista_avaliacoes = leituras_orm.avaliacoes_do_aluno(
            cod_aluno,
            lambda: base._fallback_linhas(
                'avaliacao_fisica', {'cod_aluno': cod_aluno},
                ordem=('data_avaliacao', True)))
        avaliacoes = []
        for item in lista_avaliacoes or []:
            avaliacao = SimpleNamespace(**item)
            if hasattr(avaliacao, 'data_avaliacao') and isinstance(avaliacao.data_avaliacao, str):
                try:
                    avaliacao.data_avaliacao = datetime.strptime(avaliacao.data_avaliacao, '%Y-%m-%d').date()
                except ValueError:
                    pass
            avaliacoes.append(avaliacao)
        avaliacoes = sorted(
            avaliacoes, key=lambda x: x.data_avaliacao, reverse=True)
        lista = [
            {
                'data_avaliacao': str(av.data_avaliacao),
                'peso': av.peso,
                'altura': av.altura,
                'imc': av.imc,
                'cod_instrutor': av.cod_instrutor,
                'cod_aluno': av.cod_aluno,
                'observacoes': getattr(av, 'observacoes', ''),
                'validade_ate': str(getattr(av, 'validade_ate', '') or ''),
                'validade_status': status_validade(
                    getattr(av, 'validade_ate', None)),
            }
            for av in avaliacoes
        ]
        return lista, (lista[0] if avaliacoes else None)
    except Exception:
        raise ErroDominio("Erro ao buscar avaliações.")


def adicionar_treino(contexto, dados, cod_instrutor,
                     aluno_do_instrutor):

    contexto.exigir_escrita()
    try:
        data = dados
        cod_aluno = data.get('cod_aluno')
        tipo_treino = data.get('tipo_treino')
        # Sem data no formulario, o treino comeca hoje em Sao Paulo.
        # Ano absurdo (ex.: 0026, erro comum no input date) tambem cai
        # para hoje, senao o treino some do grafico e das listas.
        data_inicio_parseada = _parse_data(data.get('data_inicio'))
        if data_inicio_parseada is None or data_inicio_parseada.year < 2000:
            data_inicio_parseada = _hoje_sp()
        data_inicio = data_inicio_parseada.isoformat()
        dia_semana = data.get('dia_semana')

        if not all([cod_aluno, cod_instrutor, tipo_treino, dia_semana]):
            raise ErroDominio("Todos os campos obrigatórios devem ser preenchidos.")
        validade_treino = parse_data(data.get('data_final'))
        if validade_treino is None:
            raise ErroDominio(
                "Informe a validade do treino (data final).")
        if validade_treino < data_inicio_parseada:
            raise ErroDominio(
                "A validade do treino não pode ser antes do início.")

        if not aluno_do_instrutor(int(cod_aluno)):
            raise ErroDominio("Aluno não vinculado a este instrutor.", status=403)

        treino_payload = {
            "tipo_treino": tipo_treino,
            "cod_aluno": int(cod_aluno),
            "cod_instrutor": int(cod_instrutor),
            "objetivo": data.get('objetivo', ''),
            "observacoes": data.get('observacoes', ''),
            "data_inicio": data_inicio,
            "data_final": validade_treino.isoformat(),
            "dia_semana": dia_semana
        }

        def fallback_supabase(dados):
            # Fase 4: PK da sequence da tabela, como no ORM;
            # carimbo de criacao para o grafico da semana.
            registro = {chave: valor for chave, valor in dados.items()
                        if chave != 'cod_treino'}
            registro['criado_em'] = datetime.now(FUSO_SP).isoformat()
            resposta = (base.supabase.table('treino')
                        .insert(registro).execute())
            linhas = resposta.data or []
            return linhas[0].get('cod_treino') if linhas else None

        cod_treino = escritas_orm.criar_treino(
            treino_payload, fallback_supabase)

        _notificar(contexto, [('aluno', int(cod_aluno))],
                   'treino_novo', 'Novo treino para você',
                   f"Você recebeu um novo treino ({tipo_treino}), válido até {validade_treino.strftime('%d/%m/%Y')}. Abra seu perfil para ver os exercícios.",
                   'treino', cod_treino)
        return Resultado(dados={"status": "success", "cod_treino": cod_treino,
                             "cod_aluno": int(cod_aluno),
                             "tipo_treino": tipo_treino,
                             "data_inicio": data_inicio})

    except ErroDominio:
        raise
    except (RuntimeError, IntegrityError, ValueError) as erro:
        raise ErroDominio(
            "Erro ao criar treino.",
            dados={"erro": str(erro) or 'Não foi possível criar o treino. Confira os dados e tente novamente.'})
    except Exception:
        logger.exception('Erro inesperado ao criar treino')
        raise ErroDominio("Erro inesperado. Tente novamente.", status=500)


def _carga_valida(valor):
    """Carga em kg: vazia vira None, nunca negativa/infinita."""
    if valor in (None, ""):
        return None
    carga = float(str(valor).replace(",", ".")
                  if isinstance(valor, str) else valor)
    if not math.isfinite(carga) or carga < 0:
        raise ValueError("carga invalida")
    return carga


def editar_exercicio(contexto, cod_exercicio, dados,
                     treino_do_instrutor):
    """Instrutor dono edita o exercicio, carga incluida."""
    contexto.exigir_escrita()
    linha = base._linha('exercicio', 'cod_exercicio', cod_exercicio)
    if not linha or not treino_do_instrutor(linha.get('cod_treino')):
        raise ErroDominio("Exercício não vinculado a este instrutor.",
                          status=403)
    try:
        preparado = {
            "exercicio": str(dados.get("exercicio") or "").strip(),
            "serie": int(dados.get("serie")),
            "repeticao": int(dados.get("repeticao")),
            "intervalo": str(dados.get("intervalo") or "").strip(),
            "carga": _carga_valida(dados.get("carga")),
        }
    except (TypeError, ValueError):
        raise ErroDominio(
            "Confira série, repetição e carga (kg, zero ou mais).")
    if not preparado["exercicio"] or preparado["serie"] <= 0 \
            or preparado["repeticao"] <= 0:
        raise ErroDominio(
            "Confira exercício, série e repetição.")
    try:
        alterados = escritas_orm.atualizar_exercicio(
            cod_exercicio, preparado,
            lambda dados_supabase: tenant.filtrar_query_supabase(
                base.supabase.table('exercicio')
                .update(dados_supabase)
                .eq('cod_exercicio', cod_exercicio),
                coluna_existe=leituras_orm.coluna_tenant_existe())
            .execute())
    except Exception:
        logger.exception('Erro ao editar exercicio %s', cod_exercicio)
        raise ErroDominio(
            "Não foi possível editar o exercício agora.",
            status=500)
    if not alterados:
        raise ErroDominio("Exercício não encontrado.", status=404)
    linha_treino = base._linha(
        'treino', 'cod_treino', linha.get('cod_treino'))
    _notificar(contexto,
               [('aluno', linha_treino.get('cod_aluno'))],
               'exercicio_editado', 'Exercício atualizado',
               f"Seu instrutor atualizou o exercício {preparado['exercicio']} do seu treino.",
               'treino', linha.get('cod_treino'))
    return Resultado(
        dados={"status": "success", "exercicio": preparado},
        mensagem="Exercício atualizado com sucesso.")


def adicionar_exercicios(contexto, dados, treino_do_instrutor):

    contexto.exigir_escrita()
    try:
        data = dados
        exercicios = data.get('exercicios', [])

        if not exercicios or not isinstance(exercicios, list):
            raise ErroDominio("A lista de exercícios é obrigatória.")

        for ex in exercicios:
            if not isinstance(ex, dict):
                raise ErroDominio("Exercício inválido na lista.")
            if not treino_do_instrutor(ex.get('cod_treino')):
                raise ErroDominio("Treino não vinculado a este instrutor.", status=403)

        # Valida todos antes de gravar qualquer um: lista com item
        # invalido nao pode deixar metade dos exercicios no treino.
        payloads = []
        for ex in exercicios:
            for campo in ('cod_treino', 'exercicio', 'serie',
                          'repeticao', 'intervalo'):
                if ex.get(campo) in (None, ''):
                    raise ErroDominio(f"O campo {campo} é obrigatório.")
            try:
                payloads.append({
                    "cod_treino": int(ex["cod_treino"]),
                    "exercicio": str(ex["exercicio"]).strip(),
                    "serie": int(ex["serie"]),
                    "repeticao": int(ex["repeticao"]),
                    "intervalo": str(ex["intervalo"]),
                    "carga": _carga_valida(ex.get("carga")),
                })
            except (TypeError, ValueError):
                raise ErroDominio("Confira série, repetição e carga (kg, zero ou mais) dos exercícios.")
            if not payloads[-1]["exercicio"]:
                raise ErroDominio("O campo exercicio é obrigatório.")

        def fallback_supabase(itens):
            # Um insert em lote: nao grava metade se falhar.
            base.supabase.table('exercicio').insert(itens).execute()
            return len(itens)

        escritas_orm.criar_exercicios(payloads, fallback_supabase)

        linha_treino = base._linha('treino', 'cod_treino', exercicios[0].get('cod_treino'))
        _notificar(contexto, [('aluno', linha_treino.get('cod_aluno'))],
                   'exercicios_novos', 'Exercícios atualizados no seu treino',
                   f"{len(exercicios)} exercício(s) foram adicionados ao seu treino.",
                   'treino', exercicios[0].get('cod_treino'))
        return Resultado(dados={"status": "success"}, mensagem="Exercícios cadastrados com sucesso.")

    except ErroDominio:
        raise
    except (RuntimeError, IntegrityError) as erro:
        raise ErroDominio(
            "Erro ao criar exercício.",
            dados={"erro": str(erro) or 'Não foi possível criar o exercício. Confira os dados e tente novamente.'})
    except Exception:
        logger.exception('Erro inesperado ao criar exercicios')
        raise ErroDominio("Erro inesperado. Tente novamente.", status=500)
