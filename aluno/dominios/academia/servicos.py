"""Servicos da academia: gestao do admin sem impersonacao.

Cadastro, edicao e exclusao de aluno/instrutor, plano, agenda
e dados da dashboard, sem request/template (Fase 3). Tenant,
trial somente-leitura, flag de aulas e limite de alunos ativos
do plano travam aqui, via ContextoOperacao. A view autoriza,
le o POST e traduz Resultado/ErroDominio nas mesmas mensagens
e redirects de antes.
"""

import logging
from decimal import Decimal, InvalidOperation

from dateutil import parser
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError

from ..core import base, escritas_orm, imagens, leituras_orm, tenant
from ..core.base import (
    FUSO_SP, _completar, _foto_url, _log_erro_consulta,
    _nome_pessoa, _parse_data, limpar_none, nome_completo,
    status_bool, status_texto,
)
from ..core.servicos import ErroDominio, Resultado
from ..core.validacao import dinheiro, inteiro, texto
from ..pagamentos.servicos import (
    _todos_pagamentos_dashboard, consultar_planos_supabase,
)

logger = logging.getLogger(__name__)

MENSAGEM_SOBRENOME_0010 = (
    'O sobrenome do instrutor aguarda a migration 0010 ser '
    'aplicada (passo separado com backup). Nada foi gravado; '
    'cadastre sem sobrenome ou aplique a migration antes.')


MENSAGEM_DIA_VENCIMENTO_0023 = (
    'O dia de vencimento do aluno aguarda a migration 0023 ser '
    'aplicada (ritual de migrations, com backup). Nada foi '
    'gravado; deixe o campo vazio para usar o padrão da '
    'academia ou aplique a migration antes.')


def _dia_vencimento_post(dados_post):
    """Dia proprio postado: (presente, dia_ou_None).

    Vazio = padrao da academia. Fora de 1-31 recusa nomeando o
    campo, nunca grava dia inventado.
    """
    if "dia_vencimento" not in dados_post:
        return False, None
    bruto = str(dados_post.get("dia_vencimento") or "").strip()
    if not bruto:
        return True, None
    from ..pagamentos.vencimento import dia_valido
    dia = dia_valido(bruto)
    if dia is None:
        raise ErroDominio(
            'Confira o dia de vencimento do aluno (1 a 31) ou '
            'deixe vazio para usar o padrão da academia.')
    if not leituras_orm.coluna_dia_vencimento_aluno_existe():
        raise ErroDominio(MENSAGEM_DIA_VENCIMENTO_0023)
    return True, dia


def _exigir_coluna_sobrenome(sobrenome):
    if sobrenome and not \
            leituras_orm.coluna_sobrenome_instrutor_existe():
        raise ErroDominio(MENSAGEM_SOBRENOME_0010)


def _exigir_limite_alunos(contexto):
    """Limite do plano SaaS (B04): novo ativo so dentro do limite."""
    academia = contexto.academia
    if academia is None or academia.limite_alunos_ativos is None:
        return
    try:
        ativos = base._alunos_ativos_agora()
    except Exception:
        logger.exception('Falha ao contar alunos ativos p/ limite')
        return
    if ativos >= academia.limite_alunos_ativos:
        raise ErroDominio(base._mensagem_limite(
            academia.limite_alunos_ativos, academia.plano_saas))


def _notificar(contexto, destinatarios, *args, **kwargs):
    if contexto.notificar is not None:
        contexto.notificar(destinatarios, *args, **kwargs)


def _validar_email_opcional(email, rotulo):
    email = limpar_none(email).lower()
    if not email:
        return ''
    try:
        validate_email(email)
    except ValidationError:
        raise ErroDominio(f'Informe um e-mail válido do {rotulo}.')
    return email


def _resultado_com_convite(contexto, papel, codigo, mensagem, dados=None,
                           email='', ativo=True, aviso_email=None):
    """Cadastro salvo + convite automatico na mesma resposta.

    Falha de e-mail nao desfaz o cadastro: o popup diz que
    salvou e que o convite ficou pendente, com o motivo.
    """
    from ..contas import servicos as servicos_contas

    nivel, mensagem_convite = servicos_contas.enviar_convite_automatico(
        contexto, papel, codigo, email=email, ativo=ativo)
    dados = dict(dados or {})
    if aviso_email:
        nivel_email, mensagem_email = aviso_email
        if nivel_email == 'warning':
            nivel = 'warning'
        dados['aviso_email'] = mensagem_email
        mensagem = f'{mensagem} {mensagem_email}'
    dados['nivel'] = nivel
    dados['convite'] = mensagem_convite
    return Resultado(dados=dados,
                     mensagem=f'{mensagem} {mensagem_convite}')

class _TransicaoJaAvisada(Exception):
    pass


def _avisar_transicao_status(contexto, papel, codigo, antes, depois,
                              motivo='', origem='administracao',
                              encerrado=False):
    """Trilha unica de inativacao/reativacao (manual ou futura
    automatica, ex. inadimplencia): notificacao interna para
    quem precisa agir/ter ciencia + e-mail para a pessoa.

    So dispara em transicao real (antes != depois): salvar de
    novo com o mesmo status nao duplica aviso. Retorna
    (nivel, mensagem_email) ou None sem transicao. Falha de
    notificacao/e-mail nao desfaz o status ja gravado; o
    resultado do e-mail volta para o popup do admin.
    """
    status_antes = status_bool((antes or {}).get('status'))
    if encerrado:
        transicao = True
        ativo = False
    else:
        status_depois = status_bool((depois or {}).get('status'))
        if status_depois is None or status_antes is status_depois:
            return None
        transicao = True
        ativo = status_depois
    if not transicao:
        return None
    nome = nome_completo(
        (depois or {}).get('nome') or (antes or {}).get('nome'),
        (depois or {}).get('sobrenome')
        or (antes or {}).get('sobrenome'))
    email = ((depois or {}).get('email')
             or (antes or {}).get('email'))
    motivo = limpar_none(motivo)
    detalhe_motivo = f' Motivo: {motivo}.' if motivo else ''
    ator_papel = (contexto.ator or ('sistema', None, ''))[0]
    try:
        if papel == 'aluno':
            tipo = 'aluno_reativado' if ativo else 'aluno_inativado'
            destinatarios = [('aluno', codigo)]
            # Instrutor do aluno (antes e depois, se trocou na
            # mesma edicao) sempre tem ciencia; admin so quando
            # nao foi ele quem agiu (instrutor/sistema/inadimplencia).
            for cod in ((antes or {}).get('Cod_instrutor'),
                        (depois or {}).get(
                            'Cod_instrutor',
                            (antes or {}).get('Cod_instrutor'))):
                if cod:
                    destinatarios.append(('instrutor', cod))
            if ator_papel != 'admin':
                destinatarios.append(('admin', None))
            titulo = {
                'aluno': ('Seu cadastro foi reativado' if ativo
                          else 'Seu cadastro foi inativado'),
                'instrutor': (
                    'Seu aluno foi reativado' if ativo
                    else 'Seu aluno foi inativado'),
                'admin': ('Aluno reativado' if ativo
                          else 'Aluno inativado'),
            }
            mensagem = {
                'aluno': (
                    'Seu acesso voltou a funcionar com o mesmo '
                    'usuário e senha.' + detalhe_motivo
                    if ativo else
                    'Seu acesso está pausado. Para regularizar, '
                    'fale com a administração da academia ou com '
                    'seu instrutor.' + detalhe_motivo),
                'instrutor': (
                    f'{nome} foi '
                    + ('reativado e voltou a ter acesso.'
                       if ativo else
                       'inativado e está sem acesso no momento.')
                    + detalhe_motivo),
                'admin': (
                    f'{nome} foi '
                    + ('reativado.' if ativo else 'inativado.')
                    + detalhe_motivo),
            }
        else:
            tipo = ('instrutor_reativado' if ativo
                    else 'instrutor_inativado')
            destinatarios = [('instrutor', codigo)]
            if ator_papel != 'admin':
                destinatarios.append(('admin', None))
            titulo = {
                'instrutor': ('Seu cadastro foi reativado' if ativo
                              else 'Seu cadastro foi inativado'),
                'admin': ('Instrutor reativado' if ativo
                          else 'Instrutor inativado'),
            }
            mensagem = {
                'instrutor': (
                    'Seu acesso voltou a funcionar com o mesmo '
                    'usuário e senha.' + detalhe_motivo
                    if ativo else
                    'Seu acesso está pausado. Para regularizar, '
                    'fale com a administração da academia.'
                    + detalhe_motivo),
                'admin': (
                    f'{nome} foi '
                    + ('reativado.' if ativo else 'inativado.')
                    + detalhe_motivo),
            }
        _notificar(contexto, destinatarios, tipo, titulo, mensagem,
                   papel, codigo)
    except Exception:
        logger.exception(
            'Falha ao notificar transicao de %s %s', papel, codigo)
    from ..contas import avisos_email

    try:
        return avisos_email.enviar_aviso_status(
            contexto, papel, nome, email, ativo, motivo=motivo,
            origem=origem, encerrado=encerrado)
    except Exception:
        logger.exception(
            'Falha inesperada no aviso por e-mail de %s %s',
            papel, codigo)
        return 'warning', (
            'Aviso por e-mail pendente: falha inesperada ao '
            'enviar. O status foi alterado; avise a pessoa por '
            'outro canal.')


def _resultado_com_aviso_email(mensagem, aviso, dados=None):
    """Popup declara status gravado + resultado do e-mail."""
    if not aviso:
        return Resultado(mensagem=mensagem, dados=dados or {})
    nivel, mensagem_email = aviso
    dados = dict(dados or {})
    dados['nivel'] = nivel
    dados['aviso_email'] = mensagem_email
    return Resultado(
        mensagem=f'{mensagem} {mensagem_email}', dados=dados)


# Funil da aula experimental: um status so, o mesmo no card,
# no modal, no KPI e na notificacao.
STATUS_AULA = {
    'agendada': 'Agendada',
    'compareceu': 'Compareceu',
    'faltou': 'Faltou',
    'convertida': 'Convertida em aluno',
    'cancelada': 'Cancelada',
}
_ALIASES_STATUS_AULA = {
    'agendada': 'agendada', 'agendado': 'agendada',
    'confirmada': 'agendada', 'pendente': 'agendada',
    'compareceu': 'compareceu', 'presente': 'compareceu',
    'presenca': 'compareceu', 'presença': 'compareceu',
    'faltou': 'faltou', 'falta': 'faltou', 'ausente': 'faltou',
    'convertida': 'convertida', 'convertido': 'convertida',
    'cancelada': 'cancelada', 'cancelado': 'cancelada',
}


def status_aula(valor):
    """Status canonico da aula; desconhecido vira agendada."""
    return _ALIASES_STATUS_AULA.get(
        limpar_none(valor).lower(), 'agendada')


def resumo_aulas_experimentais(aulas):
    """KPI do funil: presenca, falta e conversao.

    Convertida conta como comparecimento para a taxa de
    presenca (o visitante avancou no funil) e a conversao e
    medida sobre quem compareceu. Sem denominador, taxa e
    None: a tela mostra traco, nunca 0% inventado.
    """
    contagem = {chave: 0 for chave in STATUS_AULA}
    for aula in aulas or []:
        if isinstance(aula, dict):
            contagem[status_aula(aula.get('status'))] += 1
    compareceram = contagem['compareceu'] + contagem['convertida']
    resolvidas = compareceram + contagem['faltou']
    return {
        **contagem,
        'total': sum(contagem.values()),
        'compareceram': compareceram,
        'taxa_presenca': (
            round(100 * compareceram / resolvidas)
            if resolvidas else None),
        'taxa_conversao': (
            round(100 * contagem['convertida'] / compareceram)
            if compareceram else None),
    }


def _preparar_aulas_experimentais(aulas, mapa_instrutores=None,
                                  planos=None, papel='admin'):
    """Enriquece aulas experimentais para card e modal de detalhes.

    So usa campos que existem em public.aulas_experimentais (nome, email,
    telefone, tipo, cod_plano_interesse, cod_instrutor, data_aula,
    hora_aula, objetivo, observacoes, status, criado_em). Campo vazio
    continua vazio: a tela mostra "Nao informado", sem inventar dado.
    Retorna (aulas, detalhes) na mesma ordem; o indice liga a linha
    clicada ao detalhe no modal.
    """
    mapa_instrutores = mapa_instrutores or {}
    mapa_planos = {}
    for plano in planos or []:
        if isinstance(plano, dict) and plano.get('id') is not None:
            mapa_planos[plano['id']] = limpar_none(plano.get('nome'))
            mapa_planos[str(plano['id'])] = limpar_none(plano.get('nome'))
    detalhes = []
    for aula in aulas or []:
        if not isinstance(aula, dict):
            continue
        cod_instrutor = aula.get('cod_instrutor')
        nome_instrutor = (limpar_none(aula.get('nome_instrutor'))
                          or mapa_instrutores.get(cod_instrutor)
                          or mapa_instrutores.get(str(cod_instrutor))
                          or 'Não atribuído')
        aula['nome_instrutor'] = nome_instrutor
        data_aula = _parse_data(aula.get('data_aula'))
        data_br = data_aula.strftime('%d/%m/%Y') if data_aula else limpar_none(aula.get('data_aula'))
        hora_curta = limpar_none(aula.get('hora_aula'))[:5]
        aula['data_br'] = data_br
        aula['hora_curta'] = hora_curta
        criado = None
        if aula.get('criado_em'):
            try:
                criado = parser.parse(str(aula['criado_em']))
                if criado.tzinfo is None:
                    criado = criado.replace(tzinfo=FUSO_SP)
                criado = criado.astimezone(FUSO_SP).strftime('%d/%m/%Y às %H:%M')
            except (ValueError, TypeError):
                criado = limpar_none(aula.get('criado_em'))
        tipo = limpar_none(aula.get('tipo')).lower()
        estado = status_aula(aula.get('status'))
        aula['status_key'] = estado
        aula['status_label'] = STATUS_AULA[estado]
        detalhes.append({
            'id': aula.get('id'),
            'status_key': estado,
            'status_label': STATUS_AULA[estado],
            'cod_instrutor': cod_instrutor,
            'cod_plano_interesse': aula.get('cod_plano_interesse'),
            'cod_aluno_convertido': aula.get(
                'cod_aluno_convertido'),
            # Converter e so do admin; presenca/falta, admin e
            # instrutor responsavel (o servidor confere de novo).
            'pode_converter': (
                papel == 'admin' and estado != 'convertida'),
            'nome': limpar_none(aula.get('nome')),
            'email': limpar_none(aula.get('email')),
            'telefone': limpar_none(aula.get('telefone')),
            'tipo_label': {'visitante': 'Visitante', 'aluno': 'Aluno novo'}.get(tipo, limpar_none(aula.get('tipo'))),
            'data_br': data_br,
            'hora_curta': hora_curta,
            'objetivo': limpar_none(aula.get('objetivo')),
            'observacoes': limpar_none(aula.get('observacoes')),
            'status': limpar_none(aula.get('status')),
            'nome_instrutor': nome_instrutor,
            'plano_nome': mapa_planos.get(aula.get('cod_plano_interesse'))
                          or mapa_planos.get(str(aula.get('cod_plano_interesse'))) or '',
            'criado_em_br': criado or '',
        })
    return aulas or [], detalhes


def editar_aluno(contexto, cod_aluno, dados_post, eh_admin,
                 eh_proprio_aluno, revogar_convite_se_mudou):
    """Admin edita qualquer aluno; instrutor, só aluno vinculado a ele.

    Ambos a partir da própria área (modal), sem impersonação.
    """
    contexto.exigir_escrita()

    def inteiro(valor):
        try:
            return int(valor) if valor not in (None, '') else None
        except (TypeError, ValueError):
            return None

    nome_digitado = (dados_post.get("nome") or '').strip()
    sobrenome = (dados_post.get("sobrenome") or '').strip()
    if "sobrenome" not in dados_post and ' ' in nome_digitado:
        nome_digitado, sobrenome = nome_digitado.split(' ', 1)
    # Nunca apagar dado: campo ausente/vazio no formulario preserva o
    # valor atual (o modal pode nao ter recebido o campo da API).
    dados = {"nome": nome_digitado}
    for campo_post, campo_banco in (("sobrenome", "sobrenome"), ("cpf", "documento"),
                                    ("email", "email"), ("telefone", "telefone")):
        valor = (dados_post.get(campo_post) or '').strip()
        if valor:
            dados[campo_banco] = valor
    if sobrenome and "sobrenome" not in dados:
        dados["sobrenome"] = sobrenome
    status_novo = status_bool(dados_post.get("status"))
    if status_novo is not None:
        dados["status"] = status_novo
    if inteiro(dados_post.get("Cod_instrutor")) is not None:
        dados["Cod_instrutor"] = inteiro(dados_post.get("Cod_instrutor"))
    if inteiro(dados_post.get("plano")) is not None:
        dados["Cod_plano"] = inteiro(dados_post.get("plano"))
    # Dia de vencimento proprio, junto do plano: so o admin
    # registra/altera (instrutor e o proprio aluno nao mudam o
    # vencimento via POST forjado; a trava de permitidos abaixo
    # ja barra, e aqui ele nem entra sem ser admin).
    if eh_admin:
        dia_presente, dia_vencimento = _dia_vencimento_post(
            dados_post)
        if dia_presente:
            dados["dia_vencimento"] = dia_vencimento
    if dados.get('email'):
        dados['email'] = _validar_email_opcional(
            dados['email'], 'aluno')
    if not dados["nome"] and (eh_admin or eh_proprio_aluno):
        raise ErroDominio('Informe o nome do aluno.')
    antes = base._linha('aluno', 'cod_aluno', cod_aluno)
    if not antes:
        raise ErroDominio('', status=403)
    if not eh_admin:
        # Minimizacao LGPD: instrutor ajusta so telefone/e-mail do
        # aluno dele; documento, status, plano, instrutor e nome
        # nao sao editaveis nem via POST forjado. Aluno no proprio
        # cadastro segue a mesma trava de contato/nome.
        permitidos = {"email", "telefone"}
        if eh_proprio_aluno:
            permitidos |= {"nome", "sobrenome"}
        dados = {campo: valor for campo, valor in dados.items()
                 if campo in permitidos}
        if not eh_proprio_aluno:
            dados["nome"] = antes.get("nome") or nome_digitado
    if not dados.get("nome"):
        dados["nome"] = antes.get("nome") or ''
    if eh_admin:
        # Relacao cruzada recusada antes de qualquer escrita.
        if dados.get('Cod_instrutor') is not None and not base._linha(
                'instrutor', 'cod_instrutor',
                dados['Cod_instrutor']):
            raise ErroDominio('', status=403)
        if dados.get('Cod_plano') is not None and not base._linha(
                'planos', 'id', dados['Cod_plano']):
            raise ErroDominio('', status=403)
    if dados.get('status') is True \
            and status_bool(antes.get('status')) is not True:
        # Ativar legado/importado exige estado final completo:
        # sem plano nao ha mensalidade/Pix; sem instrutor o
        # aluno fica orfao de treino, avaliacao e conferencia.
        cod_instrutor_final = dados.get(
            'Cod_instrutor', antes.get('Cod_instrutor'))
        cod_plano_final = dados.get(
            'Cod_plano', antes.get('Cod_plano'))
        faltando = []
        if not cod_instrutor_final or not base._linha(
                'instrutor', 'cod_instrutor', cod_instrutor_final):
            faltando.append('instrutor')
        if not cod_plano_final or not base._linha(
                'planos', 'id', cod_plano_final):
            faltando.append('plano')
        if faltando:
            raise ErroDominio(
                'Para ativar o aluno, vincule '
                + ' e '.join(faltando)
                + ' antes de salvar.')
        if eh_admin:
            _exigir_limite_alunos(contexto)
    try:
        escritas_orm.atualizar_aluno(
            cod_aluno, dados,
            lambda dados_supabase: tenant.filtrar_query_supabase(
                base.supabase.table("aluno")
                .update(dados_supabase).eq("cod_aluno", cod_aluno),
                coluna_existe=leituras_orm.coluna_tenant_existe())
            .execute())
    except Exception as e:
        logger.exception('Erro ao atualizar aluno %s', cod_aluno)
        raise ErroDominio('Nao foi possivel atualizar o aluno agora. Tente de novo em alguns minutos.')
    if eh_admin and "dia_vencimento" in dados and \
            antes.get('dia_vencimento') != dados['dia_vencimento']:
        # Assinatura viva acompanha o novo dia (Pix Automatico
        # recalcula a proxima; cartao MP ja autorizado nao muda
        # data no provedor, vale da proxima autorizacao/ciclo).
        try:
            from ..pagamentos import servicos_metodos
            from ..pagamentos.vencimento import (
                config_academia, dia_efetivo)
            servicos_metodos.atualizar_dia_assinaturas(
                contexto.academia_id, cod_aluno,
                dia_efetivo(
                    {**antes, "dia_vencimento":
                     dados["dia_vencimento"]},
                    config_academia(
                        contexto.academia_id,
                        academia=contexto.academia)))
        except Exception:
            logger.exception(
                'Aluno %s salvo, mas assinatura nao acompanhou '
                'o dia de vencimento', cod_aluno)
    revogar_convite_se_mudou('aluno', cod_aluno, antes, dados)
    aviso_email = _avisar_transicao_status(
        contexto, 'aluno', cod_aluno, antes, dados,
        motivo=dados_post.get('motivo_status'))
    # Notificacao e efeito colateral: falha aqui nao pode virar
    # "Erro ao atualizar aluno" depois de o aluno ja ter sido salvo.
    # Com transicao de status, o aviso explicito acima substitui
    # o generico de edicao (sem duplicar para instrutor/aluno).
    try:
        if aviso_email is not None:
            raise _TransicaoJaAvisada
        mudancas = []
        if antes.get('Cod_instrutor') != dados.get('Cod_instrutor', antes.get('Cod_instrutor')):
            mudancas.append('instrutor alterado para ' + (
                _nome_pessoa('instrutor', 'cod_instrutor', dados.get('Cod_instrutor'), 'novo instrutor')))
        if antes.get('Cod_plano') != dados.get('Cod_plano', antes.get('Cod_plano')):
            plano = base._linha('planos', 'id', dados.get('Cod_plano'))
            mudancas.append('plano alterado para ' + (limpar_none(plano.get('nome')) or 'novo plano'))
        if 'dia_vencimento' in dados and antes.get('dia_vencimento') != dados['dia_vencimento']:
            mudancas.append(
                'vencimento agora no dia '
                + (str(dados['dia_vencimento'])
                   if dados['dia_vencimento']
                   else 'padrão da academia'))
        if 'status' in dados and status_bool(antes.get('status')) != dados['status']:
            mudancas.append('status agora é ' + ('Ativo' if dados['status'] else 'Inativo'))
        if not mudancas:
            mudancas.append('dados do cadastro atualizados')
        nome_aluno = nome_completo(dados.get('nome'), dados.get('sobrenome') or antes.get('sobrenome'))
        # Quem precisa saber: admin editando avisa aluno e
        # instrutor(es); instrutor editando avisa so o aluno;
        # aluno editando o proprio contato avisa so o instrutor
        # dele. Admin nao recebe ciencia do que nao precisa agir.
        if eh_admin:
            destinatarios = [
                ('aluno', cod_aluno),
                ('instrutor', antes.get('Cod_instrutor')),
                ('instrutor', dados.get(
                    'Cod_instrutor', antes.get('Cod_instrutor')))]
        elif eh_proprio_aluno:
            destinatarios = [
                ('instrutor', antes.get('Cod_instrutor'))]
        else:
            destinatarios = [('aluno', cod_aluno)]
        _notificar(contexto, destinatarios, 'aluno_editado',
                   {'aluno': 'Seus dados foram atualizados',
                    'instrutor': 'Cadastro do seu aluno atualizado'},
                   {'aluno': 'Os seus dados foram atualizados: '
                    + '; '.join(mudancas) + '.',
                    'instrutor': f"{nome_aluno}: "
                    + '; '.join(mudancas) + '.'},
                   'aluno', cod_aluno)
    except _TransicaoJaAvisada:
        pass
    except Exception:
        logger.exception('Aluno %s atualizado, mas falhou ao notificar', cod_aluno)
    email_mudou = bool(dados.get('email')) and (
        limpar_none(dados.get('email')).lower()
        != limpar_none(antes.get('email')).lower())
    ativou = dados.get('status') is True and \
        status_bool(antes.get('status')) is not True
    if eh_admin and (email_mudou or ativou) and not antes.get('ID_auth'):
        return _resultado_com_convite(
            contexto, 'aluno', cod_aluno,
            'Aluno atualizado com sucesso!',
            email=dados.get('email') or antes.get('email'),
            aviso_email=aviso_email)
    return _resultado_com_aviso_email(
        'Aluno atualizado com sucesso!', aviso_email)


def editar_instrutor(contexto, cod_instrutor, dados_post,
                     revogar_convite_se_mudou):
    """Admin edita o instrutor a partir da área dele (modal)."""
    contexto.exigir_escrita()
    nome = (dados_post.get("nome") or '').strip()
    if not nome:
        raise ErroDominio('Informe o nome do instrutor.')
    # Nunca apagar dado: campo vazio/ausente preserva o valor atual.
    sobrenome = (dados_post.get("sobrenome") or '').strip()
    _exigir_coluna_sobrenome(sobrenome)
    dados = {"nome": nome}
    if sobrenome:
        dados["sobrenome"] = sobrenome
    for campo in ("num_confef", "telefone", "email", "funcao"):
        valor = (dados_post.get(campo) or '').strip()
        if valor:
            dados[campo] = valor
    if dados.get('email'):
        dados['email'] = _validar_email_opcional(
            dados['email'], 'instrutor')
    status_novo = status_bool(dados_post.get("status"))
    if status_novo is not None:
        dados["status"] = status_novo
    antes = base._linha('instrutor', 'cod_instrutor', cod_instrutor)
    if not antes:
        raise ErroDominio('', status=403)
    try:
        escritas_orm.atualizar_instrutor(
            cod_instrutor, dados,
            lambda dados_supabase: tenant.filtrar_query_supabase(
                base.supabase.table("instrutor")
                .update(dados_supabase)
                .eq("cod_instrutor", cod_instrutor),
                coluna_existe=leituras_orm.coluna_tenant_existe())
            .execute())
    except Exception as e:
        logger.exception('Erro ao atualizar instrutor %s', cod_instrutor)
        raise ErroDominio('Nao foi possivel atualizar o instrutor agora. Tente de novo em alguns minutos.')
    # Gravou: revogar convite e notificar sao efeitos colaterais.
    # Falha neles nao pode virar erro depois de o instrutor ja
    # ter sido salvo (nem deixar a view sem Resultado).
    aviso_email = None
    try:
        revogar_convite_se_mudou(
            'instrutor', cod_instrutor, antes, dados)
        aviso_email = _avisar_transicao_status(
            contexto, 'instrutor', cod_instrutor, antes, dados,
            motivo=dados_post.get('motivo_status'))
        if aviso_email is None:
            _notificar(contexto, [('instrutor', cod_instrutor)], 'instrutor_editado',
                       'Seu cadastro foi atualizado',
                       'A administração atualizou seus dados de instrutor.',
                       'instrutor', cod_instrutor)
    except Exception:
        logger.exception(
            'Instrutor %s atualizado, mas falhou ao revogar '
            'convite/notificar', cod_instrutor)
    email_mudou = bool(dados.get('email')) and (
        limpar_none(dados.get('email')).lower()
        != limpar_none(antes.get('email')).lower())
    ativou = dados.get('status') is True and \
        status_bool(antes.get('status')) is not True
    if (email_mudou or ativou) and not antes.get('ID_auth'):
        return _resultado_com_convite(
            contexto, 'instrutor', cod_instrutor,
            'Instrutor atualizado com sucesso!',
            email=dados.get('email') or antes.get('email'),
            aviso_email=aviso_email)
    return _resultado_com_aviso_email(
        'Instrutor atualizado com sucesso!', aviso_email)


def editar_proprio_instrutor(contexto, cod_instrutor, dados_post,
                             revogar_convite_se_mudou):
    """Instrutor altera o proprio e-mail/telefone (Meus dados).

    Mesma regra do aluno no app: so contato muda; nome, status,
    funcao e registro profissional nao mudam nem via corpo
    forjado. Troca de e-mail revoga convite pendente.
    """
    contexto.exigir_escrita()
    email = _validar_email_opcional(
        dados_post.get("email") or '', 'instrutor')
    if not email:
        raise ErroDominio('Informe seu e-mail.')
    telefone = (dados_post.get("telefone") or '').strip()
    digitos = ''.join(c for c in telefone if c.isdigit())
    if len(digitos) < 10 or len(digitos) > 15:
        raise ErroDominio('Informe um telefone válido com DDD.')
    antes = base._linha('instrutor', 'cod_instrutor', cod_instrutor)
    if not antes:
        raise ErroDominio('', status=403)
    dados = {"email": email, "telefone": telefone}
    try:
        escritas_orm.atualizar_instrutor(
            cod_instrutor, dados,
            lambda dados_supabase: tenant.filtrar_query_supabase(
                base.supabase.table("instrutor")
                .update(dados_supabase)
                .eq("cod_instrutor", cod_instrutor),
                coluna_existe=leituras_orm.coluna_tenant_existe())
            .execute())
    except Exception as e:
        logger.exception(
            'Erro ao atualizar contato do instrutor %s', cod_instrutor)
        raise ErroDominio(
            'Nao foi possivel atualizar seus dados agora. '
            'Tente de novo em alguns minutos.')
    try:
        revogar_convite_se_mudou(
            'instrutor', cod_instrutor, antes, dados)
    except Exception:
        logger.exception(
            'Instrutor %s atualizado, mas falhou ao revogar convite',
            cod_instrutor)
    return Resultado(mensagem='Seus dados foram atualizados.')


def _excluir_com_fallback(tabela, coluna, codigo, rotulo):
    """Exclui de verdade; se vínculo (FK) impedir, inativa e avisa.

    Retorna (ok, mensagem). Nunca quebra vínculo nem apaga histórico
    financeiro/avaliativo ligado ao registro. Pelo ORM quando
    configurado; o fallback reproduz o caminho Supabase anterior,
    com o status inativo no formato da coluna de cada tabela
    (aluno: texto 'false'; instrutor: booleano).
    """
    status_inativo = 'false' if tabela == 'aluno' else False

    def fallback_supabase():
        # H02: delete/update do fallback so na academia da sessao;
        # conferir linhas atingidas antes de dizer excluido.
        existe = leituras_orm.coluna_tenant_existe()
        try:
            resposta = tenant.filtrar_query_supabase(
                base.supabase.table(tabela).delete()
                .eq(coluna, codigo), coluna_existe=existe).execute()
            if not (resposta.data or []):
                raise ValueError('registro fora da academia')
            return 'excluido'
        except ValueError:
            raise
        except Exception:
            resposta = tenant.filtrar_query_supabase(
                base.supabase.table(tabela).update(
                    {"status": status_inativo}).eq(coluna, codigo),
                coluna_existe=existe).execute()
            if not (resposta.data or []):
                raise ValueError('registro fora da academia')
            return 'inativado'

    try:
        modo = escritas_orm.excluir_ou_inativar(
            tabela, codigo, fallback_supabase)
    except Exception:
        logger.exception('Erro ao excluir/inativar %s %s', tabela, codigo)
        return False, f'Nao foi possivel excluir {rotulo.lower()} agora. Tente de novo em alguns minutos.'
    if modo == 'inativado':
        return True, (f'{rotulo} tem registros vinculados (treinos, pagamentos ou '
                      'avaliações), então não foi apagado: foi inativado.')
    return True, f'{rotulo} excluído com sucesso!'


def excluir_aluno(contexto, cod_aluno, revogar_convite):
    contexto.exigir_escrita()
    antes = base._linha('aluno', 'cod_aluno', cod_aluno)
    if not antes:
        raise ErroDominio('', status=403)
    ok, msg = _excluir_com_fallback("aluno", "cod_aluno", cod_aluno, 'Aluno')
    if ok:
        revogar_convite('aluno', cod_aluno)
    if not ok:
        raise ErroDominio(msg)
    aviso_email = None
    if ok:
        # Excluido de verdade = encerrado; com vinculo = inativado.
        # A mesma trilha avisa instrutor no sistema e aluno por
        # e-mail, sem o texto generico anterior.
        aviso_email = _avisar_transicao_status(
            contexto, 'aluno', cod_aluno, antes,
            {'status': False, 'nome': antes.get('nome'),
             'sobrenome': antes.get('sobrenome'),
             'email': antes.get('email'),
             'Cod_instrutor': antes.get('Cod_instrutor')},
            encerrado='foi inativado' not in msg)
    return _resultado_com_aviso_email(msg, aviso_email)


def excluir_instrutor(contexto, cod_instrutor, revogar_convite):
    contexto.exigir_escrita()
    antes = base._linha('instrutor', 'cod_instrutor', cod_instrutor)
    if not antes:
        raise ErroDominio('', status=403)
    # M12: nao deixar aluno ativo orfao; redistribuir antes.
    try:
        alunos = leituras_orm.alunos(
            lambda: base._fallback_linhas('aluno'))
    except Exception:
        alunos = []
    vinculados = [
        a for a in alunos or []
        if str(a.get('Cod_instrutor')) == str(cod_instrutor)
        and status_bool(a.get('status')) is True]
    if vinculados:
        raise ErroDominio(
            f'Este instrutor tem {len(vinculados)} aluno(s) ativo(s) '
            'vinculado(s). Redistribua os alunos para outro '
            'instrutor antes de excluir ou inativar.')
    ok, msg = _excluir_com_fallback("instrutor", "cod_instrutor", cod_instrutor, 'Instrutor')
    if ok:
        revogar_convite('instrutor', cod_instrutor)
    if not ok:
        raise ErroDominio(msg)
    aviso_email = None
    if ok:
        aviso_email = _avisar_transicao_status(
            contexto, 'instrutor', cod_instrutor, antes,
            {'status': False, 'nome': antes.get('nome'),
             'sobrenome': antes.get('sobrenome'),
             'email': antes.get('email')},
            encerrado='foi inativado' not in msg)
    return _resultado_com_aviso_email(msg, aviso_email)


def cadastrar_aluno(contexto, dados_post):

    contexto.exigir_escrita()
    if True:
        aluno = {
            'nome': dados_post.get('nome'),
            'sobrenome': dados_post.get('sobrenome', ''),
            'documento': dados_post.get('cpf'),
            'email': dados_post.get('email'),
            'telefone': dados_post.get('telefone'),
            'Cod_instrutor': dados_post.get('Cod_instrutor'),
            'status': status_bool(dados_post.get('status')) is True,
            'data_nascimento': dados_post.get('data_nascimento'),
            'sexo': dados_post.get('sexo'),
            'Cod_plano': dados_post.get('plano'),
            'observacoes': dados_post.get('observacoes'),
        }
        _dia_presente, _dia = _dia_vencimento_post(dados_post)
        if _dia is not None:
            aluno['dia_vencimento'] = _dia
        if not (limpar_none(aluno['nome']) and limpar_none(aluno['email'])
                and str(aluno['Cod_instrutor'] or '').strip().isdigit()
                and str(aluno.get('Cod_plano') or '').strip().isdigit()):
            raise ErroDominio(
                'Informe nome, e-mail, instrutor e plano do aluno.')

        aluno['email'] = _validar_email_opcional(
            aluno['email'], 'aluno')
        if not base._linha('instrutor', 'cod_instrutor',
                      aluno['Cod_instrutor']):
            raise ErroDominio('Instrutor fora da sua academia.')
        if not base._linha('planos', 'id', aluno['Cod_plano']):
            raise ErroDominio('Plano fora da sua academia.')
        if aluno['status']:
            _exigir_limite_alunos(contexto)

        def fallback_supabase(dados):
            # Fase 4: sem ORM, insere direto na tabela; a PK
            # volta na linha criada pelo PostgREST.
            resposta = base.supabase.table('aluno').insert(
                dados).execute()
            linhas = resposta.data or []
            return linhas[0].get('cod_aluno') if linhas else None

        try:
            cod_aluno = escritas_orm.criar_aluno(aluno, fallback_supabase)
        except IntegrityError:
            raise ErroDominio('Já existe aluno com este e-mail ou documento.')
        except Exception:
            logger.exception('Erro ao cadastrar aluno')
            raise ErroDominio('Nao foi possivel cadastrar o aluno agora. Tente de novo em alguns minutos.')
        try:
            _notificar(contexto, [('instrutor', aluno.get('Cod_instrutor'))],
                       'aluno_novo', 'Novo aluno vinculado a você',
                       f"{nome_completo(aluno.get('nome'), aluno.get('sobrenome'))} foi cadastrado e vinculado a você.",
                       'aluno', cod_aluno)
        except Exception:
            logger.exception('Aluno %s cadastrado, mas falhou ao notificar', cod_aluno)
    return _resultado_com_convite(
        contexto, 'aluno', cod_aluno,
        'Aluno cadastrado com sucesso!',
        dados={'cod_aluno': cod_aluno}, email=aluno['email'],
        ativo=aluno['status'])


def dados_graficos():
    try:
        alunos = leituras_orm.alunos(
            lambda: base._fallback_linhas('aluno'))
        ativos = sum(1 for aluno in alunos if status_bool(aluno.get('status')) is True)
        inativos = sum(1 for aluno in alunos if status_bool(aluno.get('status')) is False)
        labels = ['Ativos', 'Inativos']
        data = [ativos, inativos]
    except Exception:
        logger.exception('Erro ao buscar dados do grafico')
        labels = ['Ativos', 'Inativos']
        data = [0, 0]
    return {'labels': labels, 'data': data}


_MESES_CURTOS = ('jan', 'fev', 'mar', 'abr', 'mai', 'jun',
                 'jul', 'ago', 'set', 'out', 'nov', 'dez')


def _graficos_dashboard(alunos, planos, pagamentos, kpi_aulas):
    """Series reais dos graficos do admin (web e app).

    Faturamento aprovado dos ultimos 6 meses pela data do
    pagamento no fuso da academia; alunos por status (desconhecido
    fora das duas barras, nunca como ativo) e por plano; aulas
    experimentais por situacao. Sem dado inventado: mes sem
    pagamento aprovado entra zerado e nomeado.
    """
    from datetime import datetime
    agora = datetime.now(FUSO_SP)
    meses = []
    ano, mes = agora.year, agora.month
    for _ in range(6):
        meses.append((ano, mes))
        mes -= 1
        if mes == 0:
            ano, mes = ano - 1, 12
    meses.reverse()
    soma = {chave: Decimal('0') for chave in meses}
    for pag in pagamentos or []:
        if str(pag.get('status') or '').strip().lower() not in (
                'approved', 'aprovado'):
            continue
        criado = pag.get('criado_em')
        momento = None
        if criado is not None:
            try:
                momento = (criado if hasattr(criado, 'year')
                           else parser.parse(str(criado)))
            except Exception:
                momento = None
        if momento is None:
            continue
        if getattr(momento, 'tzinfo', None) is not None:
            momento = momento.astimezone(FUSO_SP)
        chave = (momento.year, momento.month)
        if chave not in soma:
            continue
        try:
            valor = Decimal(str(pag.get('valor') or 0))
        except InvalidOperation:
            continue
        if valor.is_finite() and valor >= 0:
            soma[chave] += valor
    por_plano = {}
    nomes_planos = {}
    for plano in planos or []:
        if isinstance(plano, dict) and plano.get('id') is not None:
            nomes_planos[plano['id']] = limpar_none(plano.get('nome'))
            nomes_planos[str(plano['id'])] = nomes_planos[plano['id']]
    for aluno in alunos or []:
        nome = nomes_planos.get(aluno.get('Cod_plano')) or 'Sem plano'
        por_plano[nome] = por_plano.get(nome, 0) + 1
    aulas = kpi_aulas or {}
    return {
        'faturamento_meses': {
            'labels': [f"{_MESES_CURTOS[m - 1]}/{str(a)[2:]}"
                       for a, m in meses],
            'valores': [float(soma[chave]) for chave in meses],
        },
        'alunos_status': {
            'labels': ['Ativos', 'Inativos'],
            'valores': [
                sum(1 for a in alunos or []
                    if a.get('status') == 'Ativo'),
                sum(1 for a in alunos or []
                    if a.get('status') == 'Inativo')],
        },
        'alunos_plano': {
            'labels': list(por_plano.keys()),
            'valores': list(por_plano.values()),
        },
        'aulas_status': {
            'labels': ['Agendadas', 'Presentes', 'Faltas',
                       'Convertidas'],
            'valores': [aulas.get('agendada') or 0,
                        aulas.get('compareceu') or 0,
                        aulas.get('faltou') or 0,
                        aulas.get('convertida') or 0],
        },
    }


def dados_dashboard():
    erros = []
    alunos = []
    dados_api = []
    mapa_instrutores = {}

    # Ciclo pago antes do espelho do KPI reconcilia antes da
    # leitura, senao o Faturamento aprovado fica zerado com a
    # mensalidade ja paga no historico do aluno. Idempotente:
    # so grava o que falta ou diverge, nunca soma de novo.
    try:
        from ..pagamentos.servicos_metodos import (
            reconciliar_kpi_cobrancas)
        reconciliar_kpi_cobrancas(tenant.academia_id())
    except Exception:
        logger.exception(
            "Falha ao reconciliar KPI de cobrancas")

    # Buscas independentes em paralelo pelo ORM; Supabase direto
    # so como fallback sem ORM ou em erro de leitura.
    _buscas = base._paralelo(
        alunos=lambda: leituras_orm.alunos(
            lambda: base._fallback_linhas('aluno')),
        instrutores=lambda: leituras_orm.instrutores(
            lambda: base._fallback_linhas('instrutor')),
        pagamentos=_todos_pagamentos_dashboard,
        avaliacoes=lambda: leituras_orm.avaliacoes_cod_instrutor(
            lambda: base.supabase.table("avaliacao_fisica")
            .select('*').limit(1000).execute().data or []),
        treinos_validade=lambda: leituras_orm.treinos_validade(
            lambda: base.supabase.table("treino").select('*')
            .limit(1000).execute().data or []),
        agenda=lambda: leituras_orm.aulas_experimentais(
            lambda: base.supabase.table("aulas_experimentais").select("*")
            .order("data_aula", desc=False).limit(1000).execute().data or [],
            limite=1000),
        planos=consultar_planos_supabase,
    )

    try:
        if isinstance(_buscas['alunos'], Exception):
            raise _buscas['alunos']
        dados_api = _buscas['alunos'] or []
    except Exception as e:
        dados_api = []
        _log_erro_consulta('Erro ao listar alunos', e)
        erros.append('Nao foi possivel carregar os alunos agora.')

    instrutores = []
    try:
        if isinstance(_buscas['instrutores'], Exception):
            raise _buscas['instrutores']
        instrutores = _buscas['instrutores'] or []
        # No fallback a API nao devolve email/status: completar da
        # tabela, senao todo instrutor aparece Inativo/sem e-mail e
        # salvar a edicao apagava os dois. Pelo ORM ja vem completo.
        linhas_instrutor = base._linhas_supabase(
            'instrutor', 'cod_instrutor',
            [i.get('cod_instrutor') for i in instrutores])
        for instrutor in instrutores:
            _completar(instrutor, linhas_instrutor.get(instrutor.get('cod_instrutor')),
                       ('email', 'status', 'foto', 'foto_url', 'sobrenome'))
            instrutor['sobrenome'] = limpar_none(instrutor.get('sobrenome'))
            instrutor['nome'] = limpar_none(instrutor.get('nome'))
            instrutor['nome_completo'] = nome_completo(
                instrutor['nome'], instrutor['sobrenome'])
            instrutor['email'] = limpar_none(instrutor.get('email'))
            instrutor['foto_url'] = _foto_url(instrutor)
            instrutor['status'] = status_bool(instrutor.get('status'))
        # Foto nova (0013) manda sobre a legada por URL.
        imagens.aplicar_fotos(
            instrutores, 'instrutor', tenant.academia_id(),
            'cod_instrutor')
        mapa_instrutores = {
            int(instrutor['cod_instrutor']): instrutor['nome_completo']
            for instrutor in instrutores
            if str(instrutor.get('cod_instrutor') or '').strip().isdigit()
        }
    except Exception as e:
        _log_erro_consulta('Erro ao listar instrutores', e)
        erros.append('Nao foi possivel carregar os instrutores agora.')

    # --- Processa os alunos ---
    total_inativos = 0
    total_ativos = 0

    # /listar/aluno nao devolve Cod_plano/foto: completar da tabela,
    # senao o Editar sempre mostra "Sem plano".
    linhas_aluno = base._linhas_supabase(
        'aluno', 'cod_aluno', [a.get('cod_aluno') for a in dados_api])
    for aluno in dados_api:
        _completar(aluno, linhas_aluno.get(aluno.get('cod_aluno')),
                   ('Cod_instrutor', 'Cod_plano', 'foto', 'foto_url', 'documento', 'status', 'sobrenome', 'dia_vencimento'))
        aluno['foto_url'] = _foto_url(aluno)
        status = status_texto(aluno.get('status'))
        aluno['status'] = status

        # Null/vazio/desconhecido nao conta como ativo nem inativo.
        if status == 'Ativo':
            total_ativos += 1
        elif status == 'Inativo':
            total_inativos += 1

        aluno['nome'] = limpar_none(aluno.get('nome'))
        aluno['sobrenome'] = limpar_none(aluno.get('sobrenome'))
        aluno['nome_completo'] = nome_completo(
            aluno['nome'], aluno['sobrenome'])
        aluno['documento'] = limpar_none(aluno.get('documento') or aluno.get('cpf'))
        cod_instrutor = aluno.get('Cod_instrutor')
        if isinstance(cod_instrutor, str) and cod_instrutor.strip().isdigit():
            cod_instrutor = int(cod_instrutor.strip())
            aluno['Cod_instrutor'] = cod_instrutor
        aluno['nome_instrutor'] = mapa_instrutores.get(cod_instrutor, 'Não atribuído')

        alunos.append(aluno)
    imagens.aplicar_fotos(
        alunos, 'aluno', tenant.academia_id(), 'cod_aluno')
    # Vencimento: dia proprio ou padrao da academia, um valor so
    # no modal de editar e no cadastro novo (pre-preenchido).
    from ..pagamentos.vencimento import (
        config_academia, dia_efetivo, dia_padrao)
    _config_venc = config_academia(tenant.academia_id())
    vencimento_padrao_dia = dia_padrao(
        _config_venc, matricula_hoje=True)
    for aluno in alunos:
        aluno['dia_vencimento_efetivo'] = dia_efetivo(
            aluno, _config_venc)

    total_alunos = len(alunos)
    total_instrutores = len(instrutores)

    # --- Pagamentos reais (tabela pagamentos) ---
    todos_pagamentos = []
    pagamentos_recentes = []
    faturamento_aprovado = Decimal('0')
    faturamento_pendente = Decimal('0')
    qtd_aprovados = 0
    qtd_pendentes = 0
    try:
        resp_pag = _buscas['pagamentos']
        if isinstance(resp_pag, Exception):
            raise resp_pag
        todos_pagamentos = resp_pag or []
        pagamentos_recentes = todos_pagamentos[:50]
        for pag in todos_pagamentos:
            try:
                valor_pag = Decimal(str(pag.get('valor') or 0))
            except InvalidOperation:
                continue
            if not valor_pag.is_finite() or valor_pag < 0:
                continue
            status_pag = str(pag.get('status') or '').strip().lower()
            if status_pag in ('approved', 'aprovado'):
                faturamento_aprovado += valor_pag
                qtd_aprovados += 1
            elif status_pag in ('pending', 'pendente', 'in_process'):
                faturamento_pendente += valor_pag
                qtd_pendentes += 1
    except Exception:
        pagamentos_recentes = []

    soma_valores = faturamento_aprovado
    # Ultimo pago e o aprovado mais recente, nunca um pendente
    # que por acaso esta no topo da lista (M13).
    ultimo_valor_pago = Decimal('0')
    for pag in pagamentos_recentes:
        if str(pag.get('status') or '').strip().lower() in (
                'approved', 'aprovado'):
            try:
                ultimo_valor_pago = Decimal(
                    str(pag.get('valor') or 0))
            except InvalidOperation:
                ultimo_valor_pago = Decimal('0')
            break

    # --- Carga de alunos por instrutor ---
    carga = {}
    for aluno in alunos:
        cod = aluno.get('Cod_instrutor')
        if cod is not None:
            carga[cod] = carga.get(cod, 0) + 1
    for instrutor in instrutores:
        cod_i = instrutor.get('cod_instrutor')
        instrutor['total_alunos'] = carga.get(
            int(cod_i) if str(cod_i or '').strip().isdigit() else cod_i, 0)
    instrutor_menor_carga = min(instrutores, key=lambda i: i.get('total_alunos', 0), default=None)

    # --- Avaliações por instrutor (relatório) ---
    avaliacoes_por_instrutor = {}
    try:
        resp_aval = _buscas['avaliacoes']
        if isinstance(resp_aval, Exception):
            raise resp_aval
        for aval in (resp_aval or []):
            cod = aval.get('cod_instrutor')
            if cod is not None:
                avaliacoes_por_instrutor[cod] = avaliacoes_por_instrutor.get(cod, 0) + 1
    except Exception:
        avaliacoes_por_instrutor = {}
    for instrutor in instrutores:
        cod_i = instrutor.get('cod_instrutor')
        instrutor['total_avaliacoes'] = avaliacoes_por_instrutor.get(
            int(cod_i) if str(cod_i or '').strip().isdigit() else cod_i, 0)

    # --- Agenda de aulas experimentais (tabela nova, pode ainda não existir) ---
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

    # KPI validade/evolucao: ultimo treino/avaliacao por aluno.
    from ..core.validade import resumo_validade
    _treinos_val = _buscas.get('treinos_validade')
    _aval_val = _buscas.get('avaliacoes')
    kpi_validade = resumo_validade(
        [] if isinstance(_treinos_val, Exception) else (_treinos_val or []),
        [] if isinstance(_aval_val, Exception) else (_aval_val or []))
    planos = _buscas['planos'] if not isinstance(_buscas['planos'], Exception) else []
    kpi_aulas = resumo_aulas_experimentais(aulas_experimentais)
    aulas_experimentais, aulas_detalhes = _preparar_aulas_experimentais(
        aulas_experimentais, mapa_instrutores, planos, papel='admin')
    try:
        from ..contas import convites as _convites

        estados_convite = _convites.estados_primeiro_acesso()
    except Exception:
        logger.exception('Falha ao ler estados de convite')
        estados_convite = {}
    for aluno in alunos:
        estado = estados_convite.get(
            ('aluno', aluno.get('cod_aluno'))) or {}
        aluno['convite_status'] = estado.get('rotulo', '')
        aluno['convite_classe'] = estado.get('classe', '')
    for instrutor in instrutores:
        estado = estados_convite.get(
            ('instrutor', instrutor.get('cod_instrutor'))) or {}
        instrutor['convite_status'] = estado.get('rotulo', '')
        instrutor['convite_classe'] = estado.get('classe', '')
    return erros, {
        'alunos': alunos,
        'total_alunos': total_alunos,
        'total_instrutores': total_instrutores,
        'total_inativos': total_inativos,
        'total_ativos': total_ativos,
        'instrutores': instrutores,
        'instrutores_carga': sorted(instrutores, key=lambda i: i.get('total_alunos', 0), reverse=True),
        'instrutor_menor_carga': instrutor_menor_carga,
        'soma_valores': soma_valores,
        'ultimo_pagamento': ultimo_valor_pago,
        'planos': planos,
        'pagamentos_recentes': pagamentos_recentes,
        'faturamento_aprovado': faturamento_aprovado,
        'faturamento_pendente': faturamento_pendente,
        'qtd_aprovados': qtd_aprovados,
        'qtd_pendentes': qtd_pendentes,
        'aulas_experimentais': aulas_experimentais,
        'aulas_experimentais_detalhes': aulas_detalhes,
        'agenda_disponivel': agenda_disponivel,
        'vencimento_padrao_dia': vencimento_padrao_dia,
        'kpi_validade': kpi_validade,
        'kpi_aulas': kpi_aulas,
        'graficos': _graficos_dashboard(
            alunos, planos, todos_pagamentos, kpi_aulas),
    }


def cadastrar_instrutor(contexto, dados_post):
    contexto.exigir_escrita()
    nome = (dados_post.get('nome') or '').strip()
    sobrenome = (dados_post.get('sobrenome') or '').strip()
    if not nome:
        raise ErroDominio('Informe o nome do instrutor.')
    _exigir_coluna_sobrenome(sobrenome)
    email = _validar_email_opcional(
        dados_post.get('email'), 'instrutor')
    def fallback_supabase(dados):
        resp_novo = base.supabase.table("instrutor").insert(dados).execute()
        return ((resp_novo.data or [{}])[0] or {}).get('cod_instrutor')

    try:
        novo_cod = escritas_orm.criar_instrutor({
            "nome": nome,
            "sobrenome": sobrenome,
            "num_confef": dados_post.get('num_confef'),
            "telefone": dados_post.get('telefone'),
            "funcao": dados_post.get('funcao'),
            "email": email or None,
            "status": True,
        }, fallback_supabase)
    except IntegrityError:
        raise ErroDominio('Já existe instrutor com estes dados (Confef, nome e telefone).')
    except Exception as e:
        logger.exception('Erro ao cadastrar instrutor')
        raise ErroDominio('Nao foi possivel cadastrar o instrutor agora. Tente de novo em alguns minutos.')
    try:
        _notificar(contexto, [('instrutor', novo_cod)], 'instrutor_novo',
                   'Bem-vindo à equipe',
                   'Seu cadastro de instrutor foi criado pela administração.',
                   'instrutor', novo_cod)
    except Exception:
        logger.exception('Instrutor %s cadastrado, mas falhou ao notificar', novo_cod)
    return _resultado_com_convite(
        contexto, 'instrutor', novo_cod,
        'Instrutor cadastrado com sucesso!',
        dados={'cod_instrutor': novo_cod}, email=email)


def gerenciar_plano(contexto, dados_post):
    contexto.exigir_escrita()
    try:
        nome = texto(dados_post.get('nome'), 'Nome do plano', 120, True)
        valor_mensal = dinheiro(
            dados_post.get('valor_mensal'), 'Valor mensal',
            minimo_exclusivo=True)
        matricula = dinheiro(
            dados_post.get('matricula') or '0', 'Matrícula')
        plano_id = (inteiro(dados_post.get('plano_id'), 'Plano', 1, 10 ** 18)
                    if dados_post.get('plano_id') else None)
    except ValueError as erro:
        raise ErroDominio(str(erro))
    dados = {"nome": nome, "valor_mensal": float(valor_mensal),
             "matricula": float(matricula)}
    try:
        if plano_id and not base._linha('planos', 'id', plano_id):
            raise ErroDominio('', status=403)
        if plano_id:
            escritas_orm.salvar_plano(
                dados, plano_id,
                lambda dados_supabase: tenant.filtrar_query_supabase(
                    base.supabase.table("planos")
                    .update(dados_supabase).eq("id", int(plano_id)),
                    coluna_existe=leituras_orm.coluna_tenant_existe())
                .execute())
            mensagem = 'Plano atualizado com sucesso!'
            try:
                codigos = leituras_orm.codigos_alunos_do_plano(
                    int(plano_id),
                    lambda: [a.get('cod_aluno') for a in (
                        base.supabase.table('aluno').select('*')
                        .eq('Cod_plano', int(plano_id)).limit(500)
                        .execute().data or [])])
                _notificar(contexto,
                           [('aluno', codigo) for codigo in codigos],
                           'plano_editado', 'Seu plano foi atualizado',
                           f"A administração atualizou o plano {nome}: agora custa R$ {valor_mensal:,.2f} por mês. Confira no seu perfil.".replace(',', 'X').replace('.', ',').replace('X', '.'),
                           'plano', int(plano_id))
            except Exception:
                logger.exception('Falha ao notificar alunos do plano %s', plano_id)
        else:
            escritas_orm.salvar_plano(
                dados, None,
                lambda dados_supabase: base.supabase.table("planos")
                .insert(dados_supabase).execute())
            mensagem = 'Plano criado com sucesso!'
    except ErroDominio:
        raise
    except Exception:
        logger.exception('Erro ao salvar plano')
        raise ErroDominio('Nao foi possivel salvar o plano agora. Tente de novo em alguns minutos.')
    return Resultado(mensagem=mensagem)


def agendar_aula_experimental(contexto, dados_post):
    contexto.exigir_escrita()
    contexto.exigir_modulo(
        'aulas_experimentais',
        'Aulas experimentais estão desativadas nesta academia.')
    nome = (dados_post.get('nome') or '').strip()
    cod_instrutor = dados_post.get('cod_instrutor')
    data_aula = dados_post.get('data_aula')
    hora_aula = dados_post.get('hora_aula')
    if not (nome and cod_instrutor and data_aula and hora_aula):
        raise ErroDominio('Preencha nome, instrutor, data e horário da aula experimental.')
    instrutor = base._linha('instrutor', 'cod_instrutor', cod_instrutor)
    if not instrutor:
        raise ErroDominio('Instrutor fora da sua academia.')
    if status_bool(instrutor.get('status')) is False:
        raise ErroDominio(
            'Este instrutor está inativo. Reative ou escolha outro.')
    # M11: data/hora reais, no futuro (fuso da academia) e sem
    # conflito de horario do mesmo instrutor.
    from datetime import datetime, time as _time

    from django.utils import timezone as _tz
    data_obj = _parse_data(data_aula)
    try:
        hora_obj = _time.fromisoformat(str(hora_aula)[:5])
    except ValueError:
        hora_obj = None
    if data_obj is None or hora_obj is None:
        raise ErroDominio('Informe data e horário válidos da aula.')
    momento = datetime.combine(data_obj, hora_obj, tzinfo=FUSO_SP)
    if momento < _tz.now().astimezone(FUSO_SP):
        raise ErroDominio(
            'A aula experimental precisa ser em data e horário futuros.')
    try:
        agenda = leituras_orm.aulas_experimentais(
            lambda: base._fallback_linhas('aulas_experimentais'),
            cod_instrutor=int(cod_instrutor), limite=500)
    except Exception:
        agenda = []
    for outra in agenda or []:
        if status_aula(outra.get('status')) != 'agendada':
            continue
        if str(outra.get('data_aula'))[:10] == data_obj.isoformat() \
                and str(outra.get('hora_aula'))[:5] == \
                hora_obj.strftime('%H:%M'):
            raise ErroDominio(
                'Este instrutor já tem aula experimental neste horário.')
    if dados_post.get('cod_plano_interesse') and not base._linha(
            'planos', 'id', dados_post.get('cod_plano_interesse')):
        raise ErroDominio('Plano fora da sua academia.')
    try:
        escritas_orm.agendar_aula_experimental({
            "nome": nome,
            "email": dados_post.get('email') or None,
            "telefone": dados_post.get('telefone') or None,
            "tipo": dados_post.get('tipo') or 'visitante',
            "cod_plano_interesse": int(dados_post.get('cod_plano_interesse')) if dados_post.get('cod_plano_interesse') else None,
            "cod_instrutor": int(cod_instrutor),
            "data_aula": data_aula,
            "hora_aula": hora_aula,
            "objetivo": dados_post.get('objetivo') or None,
            "observacoes": dados_post.get('observacoes') or None,
            "status": "agendada",
        }, lambda dados_supabase: base.supabase.table("aulas_experimentais")
            .insert(dados_supabase).execute())
    except Exception:
        raise ErroDominio('Não foi possível agendar a aula experimental agora. Tente de novo em alguns minutos.')
    try:
        _notificar(contexto, [('instrutor', int(cod_instrutor))],
                   'aula_experimental', 'Aula experimental agendada para você',
                   f"{nome} tem aula experimental em {data_aula} às {hora_aula} com você.",
                   'aula_experimental', None)
    except Exception:
        logger.exception('Aula experimental agendada, mas falhou ao notificar instrutor %s', cod_instrutor)
    return Resultado(
        mensagem='Aula experimental agendada com sucesso!')


MENSAGEM_CONVERSAO_0012 = (
    'Converter visitante em aluno aguarda a migration 0012 '
    'ser aplicada (passo separado com backup). Nada foi '
    'gravado; a presença já pode ser marcada normalmente.')


def _aula_do_tenant(aula_id):
    """Aula da academia da sessao, ou {} (nunca de outra)."""
    try:
        return leituras_orm.aula_experimental_por_id(
            aula_id,
            lambda: (base.supabase.table('aulas_experimentais')
                     .select('*').eq('id', aula_id).limit(1)
                     .execute().data or [{}])[0] or {})
    except Exception:
        logger.exception('Falha ao ler aula experimental %s', aula_id)
        return {}


def _auditar_aula(contexto, acao, aula_id, detalhes):
    """Trilha da correcao/conversao; falha nao desfaz a regra."""
    if contexto.academia is None:
        return
    try:
        from django.contrib.auth import get_user_model

        from ...models_plataforma import AuditoriaPlataforma
        from ..contas import convites as _convites

        ator = None
        if contexto.usuario_id:
            ator = get_user_model().objects.filter(
                pk=contexto.usuario_id).first()
        AuditoriaPlataforma.objects.using(_convites.alias()).create(
            academia=contexto.academia, ator=ator,
            ator_rotulo=contexto.username or contexto.ator[2],
            acao=acao, entidade='aula_experimental',
            entidade_id=str(aula_id), detalhes=detalhes)
    except Exception:
        logger.exception(
            'Falha ao auditar %s da aula %s', acao, aula_id)


def _atualizar_aula(contexto, aula_id, dados):
    def fallback(dados_supabase):
        consulta = base.supabase.table('aulas_experimentais') \
            .update(dados_supabase).eq('id', aula_id) \
            .neq('status', 'convertida')
        if contexto.academia_id is not None:
            consulta = consulta.eq(
                'academia_id', contexto.academia_id)
        resposta = consulta.execute()
        return len(resposta.data or [])

    atingidos = escritas_orm.atualizar_aula_experimental(
        aula_id, dados, fallback, status_diferente_de='convertida')
    if atingidos == 0:
        raise ErroDominio(
            'Esta aula já foi convertida em aluno; nada foi alterado.')
    return atingidos


def _exigir_aula(contexto, aula_id):
    contexto.exigir_escrita()
    contexto.exigir_modulo(
        'aulas_experimentais',
        'Aulas experimentais estão desativadas nesta academia.')
    aula = _aula_do_tenant(aula_id)
    if not aula:
        raise ErroDominio('', status=403)
    papel, codigo, _nome = contexto.ator
    if papel == 'instrutor':
        try:
            dono = int(aula.get('cod_instrutor'))
        except (TypeError, ValueError):
            dono = None
        if dono is None or codigo is None or dono != int(codigo):
            raise ErroDominio('', status=403)
    elif papel != 'admin':
        raise ErroDominio('', status=403)
    return aula


def registrar_presenca_aula(contexto, aula_id, resultado):
    """Presenca/falta/cancelamento, com correcao auditada.

    Admin e instrutor responsavel marcam; quem marca avisa o
    outro lado. Repetir o mesmo estado nao duplica
    notificacao nem auditoria. Convertida e terminal.
    """
    from django.utils import timezone

    resultado = status_aula(resultado)
    if resultado not in ('compareceu', 'faltou', 'cancelada'):
        raise ErroDominio(
            'Informe presença, falta ou cancelamento da aula.')
    aula = _exigir_aula(contexto, aula_id)
    antes = status_aula(aula.get('status'))
    nome = limpar_none(aula.get('nome')) or 'Visitante'
    if antes == 'convertida':
        raise ErroDominio(
            'Esta aula já foi convertida em aluno; a presença '
            'não pode mais ser alterada.')
    if antes == resultado:
        return Resultado(
            mensagem=f'A aula de {nome} já estava marcada como '
                     f'{STATUS_AULA[resultado].lower()}.',
            dados={'status': resultado, 'sem_mudanca': True})
    papel = contexto.ator[0]
    try:
        _atualizar_aula(contexto, aula_id, {
            'status': resultado,
            'presenca_registrada_em': timezone.now(),
            'presenca_registrada_por': papel,
        })
    except Exception:
        logger.exception(
            'Erro ao registrar presenca da aula %s', aula_id)
        raise ErroDominio(
            'Não foi possível registrar agora. Tente de novo '
            'em alguns minutos.')
    correcao = antes in ('compareceu', 'faltou', 'cancelada')
    _auditar_aula(
        contexto,
        'aula_presenca_corrigida' if correcao
        else 'aula_presenca_registrada',
        aula_id,
        {'de': antes, 'para': resultado, 'ator_papel': papel})
    rotulo = STATUS_AULA[resultado].lower()
    tipo = {'compareceu': 'aula_presenca',
            'faltou': 'aula_falta',
            'cancelada': 'aula_cancelada'}[resultado]
    try:
        if papel == 'instrutor':
            _notificar(
                contexto, [('admin', None)], tipo,
                f'Aula experimental: {rotulo}',
                f'O instrutor marcou {rotulo} na aula '
                f'experimental de {nome}.',
                'aula_experimental', aula_id)
        else:
            _notificar(
                contexto,
                [('instrutor', aula.get('cod_instrutor'))], tipo,
                f'Aula experimental: {rotulo}',
                f'A administração marcou {rotulo} na aula '
                f'experimental de {nome} com você.',
                'aula_experimental', aula_id)
    except Exception:
        logger.exception(
            'Presenca da aula %s gravada, mas falhou ao notificar',
            aula_id)
    return Resultado(
        mensagem=f'Presença registrada: {nome} {rotulo}.'
        if resultado != 'cancelada' else
        f'Aula experimental de {nome} cancelada.',
        dados={'status': resultado})


def _digitos(valor):
    return ''.join(c for c in limpar_none(valor) if c.isdigit())


def _aluno_existente(email, telefone, documento):
    """Dedupe no tenant: e-mail, telefone ou documento iguais."""
    try:
        alunos = leituras_orm.alunos(
            lambda: base._fallback_linhas('aluno'))
    except Exception:
        logger.exception('Falha ao conferir duplicidade de aluno')
        raise ErroDominio(
            'Não foi possível conferir duplicidade agora; '
            'nada foi gravado.', status=503)
    email = limpar_none(email).lower()
    telefone = _digitos(telefone)
    documento = _digitos(documento)
    for aluno in alunos or []:
        if email and limpar_none(aluno.get('email')).lower() == email:
            return aluno
        # Telefone compartilhado (familia/recepcao) sozinho nao
        # vincula: exige e-mail ou documento junto (S06).
        if telefone and len(telefone) >= 10 and email and \
                _digitos(aluno.get('telefone')) == telefone and \
                limpar_none(aluno.get('email')).lower() == email:
            return aluno
        if documento and \
                _digitos(aluno.get('documento')) == documento:
            return aluno
    return None


def converter_aula_em_aluno(contexto, aula_id, dados_post):
    """Visitante vira aluno: cadastro, convite e vinculo.

    So admin converte. Plano e instrutor obrigatorios (mesma
    regra do cadastro manual). Ja existindo aluno com o mesmo
    e-mail/telefone/documento na academia, nada duplica: a
    aula vincula ao cadastro existente.
    """
    from django.utils import timezone

    if contexto.ator[0] != 'admin':
        raise ErroDominio('', status=403)
    aula = _exigir_aula(contexto, aula_id)
    if status_aula(aula.get('status')) == 'convertida':
        raise ErroDominio(
            'Esta aula já foi convertida em aluno.')
    if not leituras_orm.coluna_conversao_aula_existe():
        raise ErroDominio(MENSAGEM_CONVERSAO_0012)
    nome = (dados_post.get('nome')
            or limpar_none(aula.get('nome'))).strip()
    sobrenome = (dados_post.get('sobrenome') or '').strip()
    if not sobrenome and ' ' in nome:
        nome, sobrenome = nome.split(' ', 1)
    email = (dados_post.get('email')
             or limpar_none(aula.get('email'))).strip()
    telefone = (dados_post.get('telefone')
                or limpar_none(aula.get('telefone'))).strip()
    documento = (dados_post.get('cpf')
                 or dados_post.get('documento') or '').strip()
    objetivo = (dados_post.get('objetivo')
                or limpar_none(aula.get('objetivo'))).strip()
    # S06: reivindica a aula atomicamente antes de criar aluno;
    # a segunda conversao concorrente perde aqui e nao duplica.
    status_anterior = status_aula(aula.get('status'))
    _atualizar_aula(contexto, aula_id, {
        'status': 'convertida',
        'convertida_em': timezone.now(),
    })
    try:
        return _converter_reivindicada(
            contexto, aula, aula_id, nome, sobrenome, email,
            telefone, documento, objetivo, dados_post)
    except Exception:
        # Devolve a aula ao estado anterior para tentar de novo.
        try:
            escritas_orm.atualizar_aula_experimental(
                aula_id, {'status': status_anterior,
                          'cod_aluno_convertido': None,
                          'convertida_em': None},
                lambda dados: base.supabase.table(
                    'aulas_experimentais').update(dados).eq(
                        'id', aula_id).execute())
        except Exception:
            logger.exception(
                'Falha ao devolver aula %s apos erro', aula_id)
        raise


def _converter_reivindicada(contexto, aula, aula_id, nome,
                            sobrenome, email, telefone, documento,
                            objetivo, dados_post):
    from django.utils import timezone
    existente = _aluno_existente(email, telefone, documento)
    if existente is not None:
        cod_aluno = existente.get('cod_aluno')
        mensagem = (
            'Visitante já era aluno: a aula foi vinculada ao '
            'cadastro existente, sem duplicar.')
        dados_resultado = {'cod_aluno': cod_aluno,
                           'ja_existia': True}
    else:
        resultado = cadastrar_aluno(contexto, {
            'nome': nome, 'sobrenome': sobrenome,
            'cpf': documento, 'email': email,
            'telefone': telefone,
            'Cod_instrutor': dados_post.get('Cod_instrutor')
            or aula.get('cod_instrutor'),
            'plano': dados_post.get('plano')
            or aula.get('cod_plano_interesse'),
            'status': dados_post.get('status') or 'true',
            'dia_vencimento': dados_post.get('dia_vencimento'),
            'data_nascimento': dados_post.get('data_nascimento'),
            'sexo': dados_post.get('sexo'),
            'observacoes': (
                f'Objetivo na aula experimental: {objetivo}'
                if objetivo else None),
        })
        cod_aluno = resultado.dados.get('cod_aluno')
        mensagem = (
            'Visitante convertido: cadastro criado e convite '
            'de primeiro acesso enviado.')
        # Popup honesto: se o convite ficou pendente, o texto
        # do cadastro ja diz o motivo.
        if resultado.dados.get('nivel') == 'warning':
            mensagem = resultado.mensagem
        dados_resultado = {'cod_aluno': cod_aluno,
                           'nivel': resultado.dados.get(
                               'nivel', 'success')}
    try:
        escritas_orm.atualizar_aula_experimental(
            aula_id, {
                'status': 'convertida',
                'cod_aluno_convertido': cod_aluno,
                'convertida_em': timezone.now(),
            },
            lambda dados: base.supabase.table(
                'aulas_experimentais').update(dados).eq(
                    'id', aula_id).execute())
    except Exception:
        logger.exception(
            'Aluno %s criado, mas falhou vincular aula %s',
            cod_aluno, aula_id)
        dados_resultado['nivel'] = 'warning'
        return Resultado(
            mensagem='Aluno cadastrado, mas o vínculo com a '
                     'aula não foi gravado. Converter de novo '
                     'vincula sem duplicar o cadastro.',
            dados=dados_resultado)
    _auditar_aula(
        contexto, 'aula_convertida_em_aluno', aula_id,
        {'cod_aluno': cod_aluno,
         'ja_existia': bool(existente),
         'objetivo': objetivo})
    try:
        _notificar(
            contexto,
            [('instrutor', aula.get('cod_instrutor'))],
            'aula_convertida', 'Visitante convertido em aluno',
            f'{nome_completo(nome, sobrenome)} virou aluno '
            'a partir da aula experimental com você.',
            'aula_experimental', aula_id)
    except Exception:
        logger.exception(
            'Conversao da aula %s gravada, mas falhou ao '
            'notificar instrutor', aula_id)
    return Resultado(mensagem=mensagem, dados=dados_resultado)
