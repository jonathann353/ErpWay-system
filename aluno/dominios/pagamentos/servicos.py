"""Servicos de pagamentos: Pix manual, webhook e faturamento.

Regra de negocio sem request/template (Fase 3): a view autoriza,
le a entrada e traduz Resultado/ErroDominio na mesma resposta
de antes. Valor nasce do plano no servidor; webhook assinado
nunca aprova pelo payload (B06). Tenant, trial somente-leitura
e flag do Pix travam aqui tambem, via ContextoOperacao.
"""

import hashlib
import hmac
import json
import logging
import re
import time
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone
from dateutil import parser

from ..core import base, escritas_orm, leituras_orm, tenant
from ..core.base import formatar_brl, limpar_none, nome_completo
from ..core.servicos import ErroDominio, Resultado
from . import gateway as gateway_mod
from . import pix as pix_mod
from .mercadopago_diag import cpf_valido, resumir_erro_mp, tipo_credencial

logger = logging.getLogger(__name__)

STATUS_PIX_PENDENTE = pix_mod.STATUS_PENDENTES
STATUS_PIX_CANCELADO = pix_mod.STATUS_CANCELADO

# Pix gerado vale 30 minutos: date_of_expiration no provedor,
# contador na tela e, ao expirar, cancela provedor+registro
# (nunca QR vencido pagavel nem segundo QR por cima).
PRAZO_PIX_MINUTOS = 30


def _expira_pix(criado_em=None):
    base = criado_em or timezone.now()
    if isinstance(base, str):
        try:
            base = datetime.fromisoformat(
                base.replace("Z", "+00:00"))
        except ValueError:
            base = timezone.now()
    if timezone.is_naive(base):
        base = timezone.make_aware(
            base, timezone.get_current_timezone())
    return base + timedelta(minutes=PRAZO_PIX_MINUTOS)


def _dados_pix(valor, status, mp_payment_id, qr_code,
               qr_code_base64, criado_em=None, expira_em=None):
    return {'valor': valor, 'status': status,
            'mp_payment_id': str(mp_payment_id or ''),
            'qr_code': qr_code,
            'qr_code_base64': qr_code_base64 or '',
            'expira_em': expira_em or _expira_pix(
                criado_em).isoformat()}

def _todos_pagamentos_dashboard(tamanho_pagina=1000):
    """Todos os pagamentos para os KPIs, sem teto silencioso.

    Com ORM configurado le direto do PostgreSQL; sem ORM, pagina o
    PostgREST como antes. A tabela de recentes continua mostrando
    so os 50 primeiros na view.
    """
    return leituras_orm.pagamentos_dashboard(
        lambda: _todos_pagamentos_dashboard_supabase(tamanho_pagina))


def _todos_pagamentos_dashboard_supabase(tamanho_pagina=1000):
    linhas = []
    inicio = 0
    while True:
        resp = base.supabase.table('pagamentos') \
            .select('*') \
            .order('criado_em', desc=True) \
            .range(inicio, inicio + tamanho_pagina - 1).execute()
        pagina = resp.data or []
        linhas.extend(pagina)
        if len(pagina) < tamanho_pagina:
            return linhas
        inicio += tamanho_pagina


def plano_atual_do_aluno(cod_aluno):
    """Plano vigente lido do banco (Cod_plano + planos via ORM).

    A mensalidade exibida nao pode vir do ultimo pagamento: se o admin
    troca o plano, o banco muda na hora e a tela do aluno tem que
    mostrar o plano/valor novos, igual ao Pix, que ja le do banco.
    """
    try:
        linha = leituras_orm.aluno_por_id(
            cod_aluno,
            lambda: (base.supabase.table('aluno').select('*')
                     .eq('cod_aluno', cod_aluno)
                     .execute().data or [{}])[0] or {})
        cod_plano = linha.get('Cod_plano')
        if not cod_plano:
            return {}
        plano = leituras_orm.plano_por_id(
            cod_plano,
            lambda: (base.supabase.table('planos').select('*')
                     .eq('id', cod_plano).execute().data or [{}])[0] or {})
        if not plano:
            return {'Cod_plano': cod_plano}
        return {'Cod_plano': cod_plano, 'plano_nome': limpar_none(plano.get('nome')),
                'valor_mensalidade': plano.get('valor_mensal'),
                'valor_mensalidade_fmt': formatar_brl(plano.get('valor_mensal'))}
    except Exception:
        logger.exception('Falha ao buscar plano atual do aluno %s', cod_aluno)
        return {}


def _atualizar_status_supabase(mp_payment_id, dados):
    """Fallback Supabase com a mesma condicao de estado do ORM."""
    dados = dict(dados)
    atuais = dados.pop('_status_atuais', [])
    query = tenant.filtrar_query_supabase(
        base.supabase.table('pagamentos').update(dados).eq(
            'mp_payment_id', str(mp_payment_id)),
        coluna_existe=leituras_orm.coluna_tenant_existe())
    if atuais:
        query = query.in_('status', atuais)
    return query.execute()


def _cancelar_pix_no_mercado_pago(mp_payment_id, academia_id=None):
    """Cancela no Mercado Pago. Retorna (ok, status_final)."""
    if not mp_payment_id or str(mp_payment_id).startswith('intencao:'):
        return True, 'cancelled'
    try:
        resp = gateway_mod.sdk_da_academia(academia_id).payment().update(str(mp_payment_id), {"status": "cancelled"})
    except Exception:
        logger.exception('Falha ao cancelar Pix %s no Mercado Pago', mp_payment_id)
        return False, None
    corpo = (resp or {}).get('response') or {}
    status = pix_mod.normalizar_status(corpo.get('status'))
    if status in STATUS_PIX_CANCELADO:
        return True, 'cancelled'
    # Recusa pode ser porque ja foi pago/cancelado: confere o estado
    # real antes de decidir, para nao divergir do Mercado Pago.
    try:
        atual = (gateway_mod.sdk_da_academia(academia_id).payment().get(str(mp_payment_id)) or {}).get('response') or {}
    except Exception:
        atual = {}
    status_atual = pix_mod.normalizar_status(atual.get('status'))
    if status_atual in STATUS_PIX_CANCELADO:
        return True, 'cancelled'
    if status_atual:
        return False, status_atual
    logger.warning('Mercado Pago nao cancelou o Pix %s: %s', mp_payment_id,
                   json.dumps(resumir_erro_mp(resp), ensure_ascii=False))
    return False, status or None


def _cancelar_pix_local(pagamento, academia_id=None):
    """Cancela MP + registro local. Retorna (ok, status_final)."""
    ok, status_final = _cancelar_pix_no_mercado_pago(
        pagamento.get('mp_payment_id'),
        academia_id or pagamento.get('academia_id'))
    if not ok:
        # Sincroniza o estado real (ex.: aprovado) sem fingir
        # cancelado; a maquina de estados impede regressao.
        if status_final:
            try:
                escritas_orm.atualizar_status_pagamento(
                    pagamento.get('mp_payment_id'), status_final,
                    lambda dados: _atualizar_status_supabase(
                        pagamento.get('mp_payment_id'), dados))
            except Exception:
                logger.exception(
                    'Falha ao sincronizar status do Pix %s',
                    pagamento.get('mp_payment_id'))
        return False, status_final
    try:
        escritas_orm.atualizar_status_pagamento(
            pagamento.get('mp_payment_id'), "cancelled",
            lambda dados: _atualizar_status_supabase(
                pagamento.get('mp_payment_id'), dados))
    except Exception:
        logger.exception(
            'Pix cancelado no MP mas nao no registro local %s',
            pagamento.get('mp_payment_id'))
        return False, 'cancelled'
    return True, 'cancelled'


def _pagamentos_do_aluno(cod_aluno):
    return leituras_orm.pagamentos_do_aluno(
        cod_aluno,
        lambda: base.supabase.table('pagamentos').select('*')
        .eq('aluno', cod_aluno).execute().data or [])


def _cancelar_pix_pendentes(pagamentos, academia_id=None):
    """Cancela pendentes antigos, fail-closed (B06).

    Retorna (ok, motivo): leitura/cancelamento sem confirmacao
    nao libera gerar outro QR pagavel; aprovado no provedor
    significa mensalidade paga.
    """
    for pagamento in pagamentos:
        if not pix_mod.eh_pendente(pagamento.get('status')):
            continue
        if not pagamento.get('mp_payment_id'):
            return False, 'erro'
        ok, status_final = _cancelar_pix_local(pagamento, academia_id)
        if not ok and pix_mod.eh_aprovado(status_final):
            return False, 'aprovado'
        if not ok:
            return False, 'erro'
    return True, None


def _buscar_pix_no_provedor(referencia, academia_id=None):
    """Busca no provedor pela referencia deterministica (H04).

    Retorna (estado, pagamento): "encontrado" com o pagamento
    verificado do provedor, "ausente" somente quando a busca
    respondeu com lista vazia (prova de que nao nasceu), ou
    "inconclusivo" em erro/timeout/resposta ilegivel -- que
    nunca libera a intencao nem autoriza um segundo QR.
    """
    try:
        resposta = gateway_mod.sdk_da_academia(academia_id).payment().search(
            {"external_reference": referencia}) or {}
    except Exception:
        logger.exception(
            'Falha ao buscar Pix por referencia %s',
            pix_mod.mascarar_id(referencia))
        return "inconclusivo", None
    http_status = resposta.get("status")
    corpo = resposta.get("response")
    if (http_status is not None and int(http_status) >= 400) \
            or not isinstance(corpo, dict) \
            or not isinstance(corpo.get("results"), list):
        logger.warning(
            'Busca Pix por referencia %s inconclusiva: %s',
            pix_mod.mascarar_id(referencia),
            json.dumps(resumir_erro_mp(resposta),
                       ensure_ascii=False))
        return "inconclusivo", None
    resultados = [
        item for item in corpo["results"]
        if isinstance(item, dict)
        and str(item.get("external_reference") or "") == referencia
        and item.get("id")]
    if not resultados:
        return "ausente", None
    if len(resultados) > 1:
        # Idempotencia deveria impedir; divergencia auditavel,
        # nunca dois QR tratados como um so em silencio.
        logger.warning(
            'Provedor devolveu %s Pix para a referencia %s',
            len(resultados), pix_mod.mascarar_id(referencia))
    def _prioridade(item):
        status = pix_mod.normalizar_status(item.get("status"))
        if pix_mod.eh_aprovado(status):
            return 0
        if pix_mod.eh_pendente(status):
            return 1
        return 2
    resultados.sort(key=_prioridade)
    return "encontrado", resultados[0]


def _linha_do_provedor(referencia, pagamento_provedor, cod_aluno,
                       email, valor, academia_id):
    transacao = ((pagamento_provedor.get("point_of_interaction")
                  or {}).get("transaction_data") or {})
    return {
        "aluno": cod_aluno,
        "email": email,
        "valor": valor,
        "status": pix_mod.normalizar_status(
            pagamento_provedor.get("status") or "pending"),
        "mp_payment_id": str(pagamento_provedor["id"]),
        "qr_code": transacao.get("qr_code"),
        "qr_code_base64": transacao.get("qr_code_base64") or "",
        "academia_id": academia_id,
        "expira_em": pagamento_provedor.get(
            "date_of_expiration") or "",
    }


def _adotar_pix_do_provedor(referencia, linha):
    """Conclui a intencao com o Pix real verificado (H04).

    Aprovado entra como pendente e transiciona em seguida para
    carimbar ``data_pagamento`` pela maquina de estados; nunca
    aprova pelo payload, so pelo estado lido do provedor.
    Retorna a linha adotada.
    """
    registro = dict(linha)
    aprovado = pix_mod.eh_aprovado(registro["status"])
    if aprovado:
        registro["status"] = "pending"

    def _concluir_supabase(registro_final):
        return (tenant.filtrar_query_supabase(
            base.supabase.table('pagamentos')
                .update({
                    'mp_payment_id': registro_final['mp_payment_id'],
                    'status': registro_final['status'],
                    'qr_code': registro_final['qr_code'],
                    'qr_code_base64':
                        registro_final['qr_code_base64'],
                })
                .eq('mp_payment_id',
                    pix_mod.mp_id_intencao(referencia))
                .eq('status', pix_mod.STATUS_INTENCAO),
            coluna_existe=leituras_orm.coluna_tenant_existe())
                .execute())

    concluiu = escritas_orm.concluir_intencao_pix(
        referencia, registro, _concluir_supabase)
    if not concluiu:
        # Webhook/outra requisicao concluiu antes: registra
        # idempotente pelo id do provedor, sem sobrescrever.
        escritas_orm.registrar_pagamento(
            registro,
            lambda registro_supabase: base.supabase
            .table('pagamentos').insert(registro_supabase)
            .execute())
    if aprovado:
        escritas_orm.atualizar_status_pagamento(
            linha["mp_payment_id"], "approved",
            lambda dados: _atualizar_status_supabase(
                linha["mp_payment_id"], dados))
    return linha


def _liberar_intencao(referencia):
    return escritas_orm.liberar_intencao_pix(
        referencia,
        lambda mp_intencao: tenant.filtrar_query_supabase(
            base.supabase.table('pagamentos').delete()
            .eq('mp_payment_id', mp_intencao)
            .eq('status', pix_mod.STATUS_INTENCAO),
            coluna_existe=leituras_orm.coluna_tenant_existe())
        .execute())


def _reconciliar_intencoes(todos, cod_aluno, email, academia_id):
    """Reconcilia intencoes Pix orfas antes de gerar (H04).

    Intencao fresca e geracao concorrente em andamento: 409.
    Intencao vencida (TTL) e conferida no provedor pela
    referencia: Pix que nasceu e adotado na lista (pendente
    devolvido/cancelado pelas regras seguintes, aprovado
    bloqueia, terminal avanca a geracao); ausencia provada
    libera a intencao; busca inconclusiva para com 502 sem
    liberar nem criar segundo QR. Muta e devolve ``todos``.
    """
    resultado = []
    for pagamento in todos:
        if pix_mod.normalizar_status(pagamento.get("status")) \
                != pix_mod.STATUS_INTENCAO:
            resultado.append(pagamento)
            continue
        referencia = pix_mod.referencia_da_intencao(
            pagamento.get("mp_payment_id"))
        if referencia is None:
            # Intencao sem referencia legivel nao prova nada:
            # nao libera, nao ignora.
            raise ErroDominio(
                'Há uma geração de Pix pendente de conferência. '
                'Fale com a academia.', status=409)
        if not pix_mod.intencao_expirada(pagamento):
            raise ErroDominio(
                'A geração do Pix já está em andamento. '
                'Aguarde alguns segundos e tente de novo.',
                status=409)
        estado, do_provedor = _buscar_pix_no_provedor(referencia)
        if estado == "inconclusivo":
            raise ErroDominio(
                'Não foi possível conferir o Pix anterior no '
                'provedor. Tente de novo em alguns minutos.',
                status=502)
        if estado == "ausente":
            try:
                _liberar_intencao(referencia)
            except Exception:
                logger.exception(
                    'Falha ao liberar intencao Pix orfa do '
                    'aluno %s', cod_aluno)
                raise ErroDominio(
                    'Não foi possível liberar a geração anterior '
                    'do Pix. Tente de novo em alguns minutos.',
                    status=502)
            continue
        valor = pagamento.get("valor")
        interpretada = pix_mod.interpretar_referencia(referencia)
        if interpretada is not None:
            valor = float(interpretada["valor"])
        if pix_mod.centavos(do_provedor.get("transaction_amount")) \
                != pix_mod.centavos(valor):
            _auditar_divergencia_pix(
                academia_id, do_provedor.get("id"),
                'valor_divergente_reconciliacao')
            raise ErroDominio(
                'O Pix anterior diverge do valor da mensalidade. '
                'Fale com a academia.', status=409)
        linha = _linha_do_provedor(
            referencia, do_provedor, cod_aluno,
            pagamento.get("email") or email, valor, academia_id)
        linha["criado_em"] = pagamento.get("criado_em")
        try:
            _adotar_pix_do_provedor(referencia, linha)
        except Exception:
            logger.exception(
                'Falha ao adotar Pix reconciliado do aluno %s',
                cod_aluno)
            raise ErroDominio(
                'Não foi possível registrar o Pix anterior. '
                'Tente de novo em alguns minutos.', status=502)
        resultado.append(linha)
    return resultado


def _auditar_divergencia_pix(academia_id, payment_id, motivo):
    """Pendencia de reconciliacao sem dado pessoal (B06)."""
    logger.warning(
        'Webhook Pix divergente (mp %s): %s',
        pix_mod.mascarar_id(payment_id), motivo)
    try:
        from ...models_plataforma import AuditoriaPlataforma

        AuditoriaPlataforma.registrar(
            'pix_webhook_divergente', academia_id=academia_id,
            entidade='pagamento',
            entidade_id=pix_mod.mascarar_id(payment_id),
            detalhes={'motivo': motivo},
            ator_rotulo='Mercado Pago')
    except Exception:
        logger.exception('Falha ao auditar divergencia Pix')


def consultar_planos_supabase():
    """Planos pelo ORM quando configurado; senao, direto do Supabase.

    O nome historico fica para nao mexer nos chamadores nesta etapa.
    """
    try:
        return leituras_orm.planos(
            lambda: base.supabase.table('planos').select('*').order('id')
            .execute().data or [])
    except Exception:
        logger.exception('Falha ao buscar planos')
        return []


def assinatura_webhook_valida(headers, payment_id):
    segredos = gateway_mod.segredos_webhook()
    if not segredos:
        return False

    x_signature = headers.get('x-signature', '')
    x_request_id = headers.get('x-request-id', '')

    partes = dict(
        item.split('=', 1) for item in x_signature.split(',') if '=' in item
    )
    ts = partes.get('ts')
    v1 = partes.get('v1')
    if not ts or not v1:
        return False
    # B02: janela de frescor contra replay de assinatura capturada.
    # ts do Mercado Pago vem em ms; aceita s tambem. Retentativa
    # legitima chega com ts novo.
    try:
        ts_num = float(ts)
    except (TypeError, ValueError):
        return False
    if ts_num > 10_000_000_000:
        ts_num /= 1000.0
    tolerancia = int(getattr(
        settings, 'MERCADO_PAGO_WEBHOOK_TOLERANCIA_SEGUNDOS', 600))
    if abs(time.time() - ts_num) > tolerancia:
        return False

    manifest = f"id:{payment_id};request-id:{x_request_id};ts:{ts};"
    return any(
        hmac.compare_digest(
            hmac.new(segredo.encode(), manifest.encode(),
                     hashlib.sha256).hexdigest(), v1)
        for segredo in segredos)


def cancelar_pix(contexto, cod_aluno, mp_payment_id):
    contexto.exigir_escrita()
    try:
        pagamento = leituras_orm.pagamento_por_mp_payment_id(
            mp_payment_id,
            lambda: (base.supabase.table('pagamentos').select('*')
                     .eq('mp_payment_id', str(mp_payment_id)).limit(1)
                     .execute().data or [{}])[0] or {}) or None
    except Exception:
        pagamento = None
    if not pagamento or pagamento.get('aluno') != cod_aluno:
        raise ErroDominio('Pix não encontrado.', status=404)
    status_atual = pix_mod.normalizar_status(pagamento.get('status'))
    if status_atual in STATUS_PIX_CANCELADO:
        return Resultado(dados={'status': 'cancelled'}, mensagem='Este Pix já estava cancelado.')
    if status_atual not in STATUS_PIX_PENDENTE:
        raise ErroDominio('Só é possível cancelar um Pix pendente. Pagamento aprovado não é cancelado.')
    ok, status_final = _cancelar_pix_local(pagamento, contexto.academia_id)
    if not ok:
        if pix_mod.eh_aprovado(status_final):
            raise ErroDominio('Este Pix já foi aprovado e não pode ser cancelado.', dados={'status': status_final})
        raise ErroDominio('Não foi possível cancelar o Pix agora. Tente de novo em alguns minutos.', status=502)
    linha_aluno = base._linha('aluno', 'cod_aluno', cod_aluno)
    nome_aluno = nome_completo(linha_aluno.get('nome'), linha_aluno.get('sobrenome')) or 'Aluno'
    contexto.notificar_admin(
               'pagamento_pix_cancelado', 'Pix de mensalidade cancelado',
               f"{nome_aluno} cancelou o Pix pendente de R$ {formatar_brl(pagamento.get('valor'))}.",
               'pagamento', None)
    return Resultado(dados={'status': 'cancelled'}, mensagem='Pix cancelado. Você pode gerar um novo quando quiser.')


def gerar_pix(contexto, cod_aluno, dados):

    contexto.exigir_escrita()
    contexto.exigir_modulo(
        'pix_manual',
        'Pagamento por Pix está desativado nesta academia. '
        'Fale com a administração para pagar a mensalidade.')
    nome = dados.get('nome')
    email = dados.get('email')
    documento_tipo = dados.get('identificationType')
    documento_numero = dados.get('identificationNumber')
    # Mesma fonte do card Faturamento: plano vigente do aluno
    # (aluno.Cod_plano -> planos.valor_mensal), lido do banco agora.
    # Nunca pagamento anterior, valor do POST ou cache.
    plano = plano_atual_do_aluno(cod_aluno)
    if not plano.get('Cod_plano'):
        raise ErroDominio('Aluno sem plano definido. Fale com a academia.')
    try:
        valor = round(float(plano.get('valor_mensalidade')), 2)
    except (TypeError, ValueError):
        valor = 0
    if valor <= 0:
        raise ErroDominio('Valor do plano não definido. Fale com a academia.')

    # Payload minimo valido do Pix (POST /v1/payments): normaliza
    # pagador e falha com mensagem clara sem chamar o provedor.
    linha_aluno_pix = base._linha('aluno', 'cod_aluno', cod_aluno)
    academia_id = contexto.academia_id or \
        linha_aluno_pix.get('academia_id')
    gateway_mod.exigir_metodo(academia_id, 'pix_manual')
    # Gateway escolhido pela academia manda tambem neste botao:
    # banco direto/outros nunca caem no Mercado Pago legado.
    if gateway_mod.gateway_da_academia(academia_id) != 'mercadopago':
        from . import servicos_metodos
        resultado = servicos_metodos.cobrar_via_gateway(
            contexto, cod_aluno, {'metodo': 'pix_manual'})
        return Resultado(dados={
            'valor': float(valor), 'status': 'pending',
            'mp_payment_id': '',
            # Banco direto/outros gateways: a cobranca mora em
            # CobrancaAluno; o id vai junto para o app poder
            # cancelar o Pix que ele mesmo gerou.
            'cobranca_id': resultado.dados.get('cobranca_id'),
            'qr_code': resultado.dados.get('qr_code', ''),
            'qr_code_base64':
                resultado.dados.get('qr_code_base64', ''),
            'expira_em': resultado.dados.get('expira_em')},
            mensagem=resultado.mensagem)
    email = (email or linha_aluno_pix.get('email') or '').strip().lower()
    nome = (nome or nome_completo(linha_aluno_pix.get('nome'),
                                  linha_aluno_pix.get('sobrenome'))
            or '').strip()
    documento = re.sub(r'\D', '', str(documento_numero or linha_aluno_pix.get('cpf') or linha_aluno_pix.get('documento') or ''))
    if len(documento) == 11:
        documento_tipo = 'CPF'
    elif len(documento) == 14:
        documento_tipo = 'CNPJ'
    erro_dados = None
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        erro_dados = 'Confira o e-mail para gerar o Pix.'
    elif len(documento) not in (11, 14):
        erro_dados = 'Confira o CPF/CNPJ para gerar o Pix (só números, 11 ou 14 dígitos).'
    elif len(documento) == 11 and not cpf_valido(documento):
        erro_dados = 'Confira o CPF para gerar o Pix (dígitos verificadores inválidos).'
    elif not nome:
        erro_dados = 'Confira o nome para gerar o Pix.'
    if erro_dados:
        raise ErroDominio(erro_dados)

    # B06: estado atual da mensalidade decide antes do provedor.
    # Leitura sem confirmacao nao gera QR novo (fail-closed).
    competencia = pix_mod.competencia_atual()
    try:
        todos = _pagamentos_do_aluno(cod_aluno)
    except Exception:
        logger.exception(
            'Falha ao ler pagamentos do aluno %s', cod_aluno)
        raise ErroDominio('Não foi possível conferir o Pix atual. '
            'Tente de novo em alguns minutos.', status=502)

    # H04: intencao orfa (crash/timeout) reconcilia com o
    # provedor antes de qualquer decisao; fresca e concorrencia.
    todos = _reconciliar_intencoes(
        todos, cod_aluno, email, academia_id)

    def _da_competencia(pagamento):
        return (pix_mod.mesma_competencia(pagamento, competencia)
                and pix_mod.centavos(pagamento.get('valor'))
                == pix_mod.centavos(valor))

    if any(pix_mod.eh_aprovado(pg.get('status'))
           and _da_competencia(pg) for pg in todos):
        raise ErroDominio('Sua mensalidade já consta como paga. '
            'Se precisar de ajuda, fale com a academia.')

    # Clique duplo/retry: pendente valido da mesma mensalidade e
    # devolvido como esta, sem chamar o provedor nem notificar.
    pendente_atual = next(
        (pg for pg in todos
         if pix_mod.eh_pendente(pg.get('status'))
         and _da_competencia(pg) and pg.get('qr_code')
         and pg.get('mp_payment_id')), None)
    expira_atual = None
    if pendente_atual:
        bruto = pendente_atual.get('expira_em')
        if bruto:
            try:
                expira_atual = datetime.fromisoformat(
                    str(bruto).replace("Z", "+00:00"))
                if timezone.is_naive(expira_atual):
                    expira_atual = timezone.make_aware(
                        expira_atual,
                        timezone.get_current_timezone())
            except ValueError:
                expira_atual = None
        if expira_atual is None:
            expira_atual = _expira_pix(
                pendente_atual.get('criado_em'))
    if pendente_atual and expira_atual <= timezone.now():
        # Vencido: cancela provedor+registro e gera novo abaixo;
        # sem cancelamento confirmado, nao gera segundo QR.
        ok_exp, motivo_exp = _cancelar_pix_pendentes(
            [pendente_atual], academia_id)
        if not ok_exp:
            raise ErroDominio(
                'Sua mensalidade já consta como paga. '
                'Se precisar de ajuda, fale com a academia.'
                if motivo_exp == 'aprovado' else
                'Não foi possível cancelar o Pix vencido. '
                'Tente de novo em alguns minutos.')
        pendente_atual['status'] = 'cancelled'
    elif pendente_atual:
        return Resultado(dados=_dados_pix(
            valor, pendente_atual.get('status') or 'pending',
            pendente_atual['mp_payment_id'],
            pendente_atual['qr_code'],
            pendente_atual.get('qr_code_base64'),
            pendente_atual.get('criado_em'),
            expira_atual.isoformat()))

    # Pendentes de outra competencia/valor so saem com
    # cancelamento confirmado no provedor.
    ok_cancelamento, motivo = _cancelar_pix_pendentes(todos, academia_id)
    if not ok_cancelamento:
        mensagem = (
            'Sua mensalidade já consta como paga. '
            'Se precisar de ajuda, fale com a academia.'
            if motivo == 'aprovado' else
            'Não foi possível cancelar o Pix pendente anterior. '
            'Tente de novo em alguns minutos.')
        raise ErroDominio(mensagem)

    geracao = sum(
        1 for pg in todos
        if _da_competencia(pg)
        and pix_mod.normalizar_status(pg.get('status')) in (
            pix_mod.STATUS_CANCELADO + pix_mod.STATUS_EXPIRADO
            + pix_mod.STATUS_RECUSADO))
    referencia = pix_mod.referencia(
        academia_id, cod_aluno, competencia,
        plano.get('Cod_plano'), valor, geracao=geracao)
    registro_intencao = {
        'aluno': cod_aluno,
        'email': email,
        'valor': valor,
        'status': pix_mod.STATUS_INTENCAO,
        'mp_payment_id': pix_mod.mp_id_intencao(referencia),
        'qr_code': None,
        'qr_code_base64': None,
    }

    def _intencao_supabase(registro):
        try:
            resposta = base.supabase.table('pagamentos').insert(
                registro).execute()
            linhas = resposta.data or []
            return (linhas[0] if linhas else registro), True
        except Exception:
            existente = (base.supabase.table('pagamentos').select('*')
                         .eq('mp_payment_id',
                             registro['mp_payment_id'])
                         .limit(1).execute().data or [])
            if existente:
                return existente[0], False
            raise

    intencao = criada = None
    for _tentativa in range(2):
        try:
            intencao, criada = escritas_orm.registrar_intencao_pix(
                registro_intencao, _intencao_supabase)
        except Exception:
            logger.exception(
                'Falha ao registrar intencao Pix do aluno %s',
                cod_aluno)
            raise ErroDominio('Não foi possível gerar o Pix agora. '
                'Tente de novo em alguns minutos.', status=502)
        if criada:
            break
        # Outra requisicao da mesma mensalidade esta gerando (ou
        # ja gerou): nunca um segundo QR.
        if pix_mod.eh_pendente(intencao.get('status')) \
                and intencao.get('qr_code'):
            return Resultado(dados=_dados_pix(valor, intencao.get('status') or 'pending', intencao.get('mp_payment_id'), intencao['qr_code'], intencao.get('qr_code_base64'), intencao.get('criado_em')))
        if pix_mod.eh_aprovado(intencao.get('status')):
            raise ErroDominio(
                'Sua mensalidade já consta como paga. '
                'Se precisar de ajuda, fale com a academia.')
        if pix_mod.normalizar_status(intencao.get('status')) \
                == pix_mod.STATUS_INTENCAO \
                and pix_mod.intencao_expirada(intencao):
            # Orfa que a leitura inicial nao viu: reconcilia e,
            # se liberada, registra a intencao de novo uma vez.
            reconciliadas = _reconciliar_intencoes(
                [intencao], cod_aluno, email, academia_id)
            if reconciliadas:
                adotada = reconciliadas[0]
                if pix_mod.eh_aprovado(adotada.get('status')):
                    raise ErroDominio(
                        'Sua mensalidade já consta como paga. '
                        'Se precisar de ajuda, fale com a academia.')
                if pix_mod.eh_pendente(adotada.get('status')) \
                        and adotada.get('qr_code'):
                    return Resultado(dados=_dados_pix(valor, adotada.get('status') or 'pending', adotada.get('mp_payment_id'), adotada['qr_code'], adotada.get('qr_code_base64'), adotada.get('criado_em')))
                raise ErroDominio(
                    'A geração do Pix já está em andamento. '
                    'Aguarde alguns segundos e tente de novo.',
                    status=409)
            continue
        raise ErroDominio('A geração do Pix já está em andamento. '
            'Aguarde alguns segundos e tente de novo.', status=409)
    if not criada:
        raise ErroDominio('A geração do Pix já está em andamento. '
            'Aguarde alguns segundos e tente de novo.', status=409)

    partes_nome = nome.split()
    payer = {
        "email": email,
        "first_name": partes_nome[0],
        "identification": {"type": documento_tipo, "number": documento},
    }
    if len(partes_nome) > 1:
        payer["last_name"] = ' '.join(partes_nome[1:])
    pagamento_data = {
        "transaction_amount": valor,
        "description": "Mensalidade Academia",
        "payment_method_id": "pix",
        "external_reference": referencia,
        "date_of_expiration": _expira_pix().isoformat(),
        "payer": payer,
    }
    url_notificacao = getattr(
        settings, 'MERCADO_PAGO_NOTIFICATION_URL', '') or ''
    if url_notificacao.startswith('https://'):
        pagamento_data["notification_url"] = url_notificacao

    try:
        try:
            from mercadopago.config import RequestOptions
            opcoes = RequestOptions()
            opcoes.custom_headers = {
                'x-idempotency-key':
                    pix_mod.chave_idempotencia(referencia)}
            pagamento_response = gateway_mod.sdk_da_academia(academia_id).payment().create(
                pagamento_data, opcoes)
        except ImportError:
            pagamento_response = gateway_mod.sdk_da_academia(academia_id).payment().create(pagamento_data)
    except Exception:
        # H04: timeout/rede e ambiguo -- o Pix pode ter nascido.
        # Busca pela referencia: se nasceu, adota e devolve; se
        # nao da para provar, a intencao fica e a proxima
        # tentativa reconcilia apos o TTL. Nunca libera no escuro.
        logger.exception(
            'Falha ao chamar o Mercado Pago para o aluno %s', cod_aluno)
        estado_busca, do_provedor = _buscar_pix_no_provedor(
            referencia, academia_id)
        if estado_busca == "encontrado":
            linha = _linha_do_provedor(
                referencia, do_provedor, cod_aluno, email, valor,
                academia_id)
            try:
                _adotar_pix_do_provedor(referencia, linha)
            except Exception:
                logger.exception(
                    'Falha ao adotar Pix apos timeout do aluno %s',
                    cod_aluno)
            if pix_mod.eh_aprovado(linha["status"]):
                raise ErroDominio(
                    'Sua mensalidade já consta como paga. '
                    'Se precisar de ajuda, fale com a academia.')
            if pix_mod.eh_pendente(linha["status"]) \
                    and linha.get("qr_code"):
                return Resultado(dados=_dados_pix(valor, linha["status"], linha["mp_payment_id"], linha["qr_code"], linha.get("qr_code_base64"), linha.get("criado_em")))
        raise ErroDominio(
            'Não foi possível confirmar a geração do Pix no '
            'provedor. Aguarde alguns minutos e tente de novo; '
            'não será gerado um segundo Pix.', status=502)
    pagamento = (pagamento_response or {}).get("response") or {}
    transacao = ((pagamento.get("point_of_interaction") or {})
                 .get("transaction_data") or {})

    if pagamento.get('id') and transacao.get('qr_code'):
        qr_code = transacao["qr_code"]
        qr_code_base64 = transacao.get("qr_code_base64") or ''
        status = pix_mod.normalizar_status(
            pagamento.get("status") or 'pending')
        mp_payment_id = str(pagamento["id"])
        registro = {
            "aluno": cod_aluno,
            "email": email,
            "valor": valor,
            "status": status,
            "mp_payment_id": mp_payment_id,
            "qr_code": qr_code,
            "qr_code_base64": qr_code_base64,
        }

        def _concluir_supabase(registro_final):
            return (tenant.filtrar_query_supabase(
                base.supabase.table('pagamentos')
                    .update({
                        'mp_payment_id': registro_final['mp_payment_id'],
                        'status': registro_final['status'],
                        'qr_code': registro_final['qr_code'],
                        'qr_code_base64':
                            registro_final['qr_code_base64'],
                    })
                    .eq('mp_payment_id',
                        pix_mod.mp_id_intencao(referencia))
                    .eq('status', pix_mod.STATUS_INTENCAO),
                coluna_existe=leituras_orm.coluna_tenant_existe())
                    .execute())

        concluiu = False
        try:
            concluiu = escritas_orm.concluir_intencao_pix(
                referencia, registro, _concluir_supabase)
        except Exception:
            # QR valido com conclusao local falha fica reconciliavel
            # pela referencia deterministica no webhook; nao mostrar
            # erro junto de QR valido nem gerar outro.
            logger.exception(
                'Pix gerado mas intencao nao concluida '
                '(aluno %s, mp %s)', cod_aluno,
                pix_mod.mascarar_id(mp_payment_id))
        if concluiu:
            linha_aluno = base._linha('aluno', 'cod_aluno', cod_aluno)
            nome_aluno = nome_completo(
                linha_aluno.get('nome'),
                linha_aluno.get('sobrenome')) or 'Aluno'
            contexto.notificar_admin(
                'pagamento_pix', 'Pix de mensalidade gerado',
                f"{nome_aluno} gerou um Pix de "
                f"R$ {formatar_brl(valor)} (status {status}).",
                'pagamento', None)
        return Resultado(dados=_dados_pix(valor, status, mp_payment_id, qr_code, qr_code_base64))

    # H04: so recusa explicita do provedor (4xx, exceto
    # 408/429) prova que o Pix nao nasceu e libera a intencao.
    # Erro ambiguo busca pela referencia antes de qualquer
    # liberacao; sem prova, a intencao fica para reconciliar.
    resumo_status = resumir_erro_mp(pagamento_response)[
        "http_status"]
    try:
        http_status = int(resumo_status)
    except (TypeError, ValueError):
        http_status = None
    recusa_explicita = (
        http_status is not None and 400 <= http_status < 500
        and http_status not in (408, 429))
    if not recusa_explicita:
        estado_busca, do_provedor = _buscar_pix_no_provedor(
            referencia, academia_id)
        if estado_busca == "encontrado":
            linha = _linha_do_provedor(
                referencia, do_provedor, cod_aluno, email, valor,
                academia_id)
            try:
                _adotar_pix_do_provedor(referencia, linha)
            except Exception:
                logger.exception(
                    'Falha ao adotar Pix apos erro ambiguo do '
                    'aluno %s', cod_aluno)
            if pix_mod.eh_aprovado(linha["status"]):
                raise ErroDominio(
                    'Sua mensalidade já consta como paga. '
                    'Se precisar de ajuda, fale com a academia.')
            if pix_mod.eh_pendente(linha["status"]) \
                    and linha.get("qr_code"):
                return Resultado(dados=_dados_pix(valor, linha["status"], linha["mp_payment_id"], linha["qr_code"], linha.get("qr_code_base64"), linha.get("criado_em")))
        if estado_busca != "ausente":
            raise ErroDominio(
                'Não foi possível confirmar a geração do Pix no '
                'provedor. Aguarde alguns minutos e tente de '
                'novo; não será gerado um segundo Pix.',
                status=502)
    try:
        _liberar_intencao(referencia)
    except Exception:
        logger.exception(
            'Falha ao liberar intencao Pix do aluno %s', cod_aluno)
    resumo_erro = resumir_erro_mp(pagamento_response)
    causa = ' '.join(
        str(c.get('description') or c.get('code') or '')
        for c in resumo_erro['causes'])
    logger.warning(
        'Mercado Pago nao criou o Pix do aluno %s: %s credencial=%s '
        'valor=%s documento=%s/%s digitos notification_url=%s',
        cod_aluno, json.dumps(resumo_erro, ensure_ascii=False),
        tipo_credencial(settings.MERCADO_PAGO_ACCESS_TOKEN), valor,
        documento_tipo, len(documento),
        'sim' if 'notification_url' in pagamento_data else 'nao')
    detalhe = (causa or str(pagamento.get('message') or '')).lower()
    if 'not_found' in detalhe:
        mensagem = ('O Mercado Pago não conseguiu gerar o Pix. '
                    'Confira se a conta recebedora tem chave Pix '
                    'cadastrada e tente de novo em alguns minutos.')
    elif 'payer' in detalhe or 'email' in detalhe \
            or 'identification' in detalhe:
        mensagem = 'Confira nome, e-mail e CPF/CNPJ e tente gerar o Pix de novo.'
    else:
        mensagem = 'Não foi possível gerar o Pix agora. Tente de novo em alguns minutos.'
    raise ErroDominio(mensagem)


def processar_webhook(contexto, corpo, headers):
    try:
        data = json.loads(corpo)
        payment_id = data.get('data', {}).get('id')
        if not payment_id:
            raise ErroDominio(
                "ID do pagamento ausente", status=400)
        payment_id = str(payment_id)
        if not assinatura_webhook_valida(headers, payment_id):
            raise ErroDominio("Assinatura inválida", status=401)
        # Nunca aprovar pelo payload: estado e valor vem da
        # consulta verificada ao provedor.
        resposta = (gateway_mod.sdk_da_academia(None).payment().get(payment_id) or {}).get(
            'response') or {}
        status = pix_mod.normalizar_status(resposta.get('status'))
        if not status:
            raise ErroDominio("Status não encontrado", status=400)
        # Cobranca SaaS (mensalidade do sistema) usa o mesmo
        # webhook, separada pela referencia; nao e mensalidade
        # de aluno e nunca cai no fluxo abaixo.
        from ..plataforma import cobranca_saas
        resultado_saas = cobranca_saas.processar_webhook(
            resposta, payment_id)
        if resultado_saas is not None:
            return resultado_saas
        # Modalidades (boleto hibrido/parcelado/ciclo): baixa
        # idempotente conferindo valor; gemeo do hibrido cancela.
        from . import servicos_metodos
        resultado_metodo = servicos_metodos.processar_evento_cobranca(
            resposta, payment_id)
        if resultado_metodo is not None:
            return resultado_metodo
        pag = leituras_orm.pagamento_por_mp_payment_id(
            payment_id,
            lambda: (base.supabase.table('pagamentos').select('*')
                     .eq('mp_payment_id', payment_id).limit(1)
                     .execute().data or [{}])[0] or {})

        if not pag:
            # Orfao: QR nasceu no provedor e o registro local
            # falhou. Reconcilia pela referencia deterministica,
            # conferindo aluno/tenant/valor verificados.
            referencia = pix_mod.interpretar_referencia(
                resposta.get('external_reference'))
            if referencia is None:
                # Sem referencia nossa, so reconcilia se ja
                # existir linha local com esse id (transicao
                # condicional); orfao desconhecido nao aprova.
                mudou = escritas_orm.atualizar_status_pagamento(
                    payment_id, status,
                    lambda dados: _atualizar_status_supabase(
                        payment_id, dados))
                if mudou:
                    return Resultado(dados={"status": "updated"})
                _auditar_divergencia_pix(
                    None, payment_id, 'referencia_desconhecida')
                return Resultado(dados={"status": "ignored"})
            academia_id = referencia['academia_id']
            valor_provedor = resposta.get('transaction_amount')
            if pix_mod.centavos(valor_provedor) != pix_mod.centavos(
                    referencia['valor']):
                _auditar_divergencia_pix(
                    academia_id, payment_id, 'valor_divergente')
                return Resultado(dados={"status": "divergent"})
            with tenant.escopo(academia_id):
                linha_aluno = base._linha(
                    'aluno', 'cod_aluno', referencia['cod_aluno'])
                if not linha_aluno:
                    _auditar_divergencia_pix(
                        academia_id, payment_id, 'aluno_fora_do_tenant')
                    return Resultado(dados={"status": "divergent"})
                transacao = (
                    (resposta.get('point_of_interaction') or {})
                    .get('transaction_data') or {})
                registro = {
                    'aluno': referencia['cod_aluno'],
                    'email': ((resposta.get('payer') or {})
                              .get('email')
                              or linha_aluno.get('email') or ''),
                    'valor': float(referencia['valor']),
                    'status': 'pending',
                    'mp_payment_id': payment_id,
                    'qr_code': transacao.get('qr_code'),
                    'qr_code_base64':
                        transacao.get('qr_code_base64') or '',
                }
                # Conclui a intencao se ela existir; senao registra
                # idempotente pelo mp_payment_id unico.
                concluiu = False
                try:
                    concluiu = escritas_orm.concluir_intencao_pix(
                        resposta.get('external_reference'), registro,
                        lambda registro_final: (
                            tenant.filtrar_query_supabase(
                            base.supabase.table('pagamentos').update({
                                'mp_payment_id': payment_id,
                                'status': 'pending',
                                'qr_code': registro['qr_code'],
                                'qr_code_base64':
                                    registro['qr_code_base64'],
                            })
                            .eq('mp_payment_id', pix_mod.mp_id_intencao(
                                resposta.get('external_reference')))
                            .eq('status', pix_mod.STATUS_INTENCAO),
                            coluna_existe=(
                                leituras_orm.coluna_tenant_existe()))
                            .execute()))
                except Exception:
                    logger.exception(
                        'Falha ao concluir intencao no webhook')
                if not concluiu:
                    escritas_orm.registrar_pagamento(
                        registro,
                        lambda registro_supabase: base.supabase
                        .table('pagamentos').insert(registro_supabase)
                        .execute())
                pag = {'aluno': referencia['cod_aluno'],
                       'academia_id': academia_id, 'status': 'pending'}

        with tenant.escopo(pag.get('academia_id')):
            mudou = escritas_orm.atualizar_status_pagamento(
                payment_id, status,
                lambda dados: _atualizar_status_supabase(
                    payment_id, dados))
            if mudou:
                linha_aluno = base._linha(
                    'aluno', 'cod_aluno', pag.get('aluno'))
                nome_aluno = nome_completo(
                    linha_aluno.get('nome'),
                    linha_aluno.get('sobrenome')) or 'Aluno'
                aprovado = pix_mod.eh_aprovado(status)
                contexto.notificar_admin(
                    'pagamento_aprovado' if aprovado
                    else 'pagamento_status',
                    'Pagamento aprovado' if aprovado
                    else 'Status do pagamento atualizado',
                    f"Mensalidade de {nome_aluno}: status {status}.",
                    'pagamento', None,
                    ator=('sistema', None, 'Mercado Pago'))
        return Resultado(dados={"status": "updated"})
    except ErroDominio:
        raise
    except Exception:
        logger.exception("Erro inesperado no webhook do Mercado Pago")
        raise ErroDominio(
            "Erro interno ao processar o webhook.", status=500)


def pagamentos_do_aluno(cod_aluno):
    pagamentos = leituras_orm.pagamentos_do_aluno(
        cod_aluno,
        lambda: base.supabase.table('pagamentos').select("*")
        .eq("aluno", cod_aluno).execute().data or [])

    # Converter strings de criado_em para datetime
    for pag in pagamentos:
        if 'criado_em' in pag and pag['criado_em']:
            pag['criado_em'] = parser.parse(pag['criado_em'])

    aluno = leituras_orm.aluno_por_id(
        cod_aluno,
        lambda: base.supabase.table('aluno').select("*")
        .eq('cod_aluno', cod_aluno).single().execute().data or {})

    return {'pagamentos': pagamentos, 'aluno': aluno,
            'cod_aluno': cod_aluno}


def sincronizar_status(contexto, payment_id):

    contexto.exigir_escrita()

    try:
        pagamento = gateway_mod.sdk_da_academia(contexto.academia_id).payment().get(payment_id)
        status = pagamento["response"]["status"]

        pag = leituras_orm.pagamento_por_mp_payment_id(
            payment_id,
            lambda: (base.supabase.table('pagamentos').select('*')
                     .eq('mp_payment_id', payment_id).limit(1)
                     .execute().data or [{}])[0] or {})
        if not pag:
            raise ErroDominio('', status=403)
        mudou = escritas_orm.atualizar_status_pagamento(
            payment_id, status,
            lambda dados: _atualizar_status_supabase(
                payment_id, dados))
        if mudou and pag.get('aluno'):
            contexto.notificar_admin(
                       'pagamento_status', 'Status do pagamento atualizado',
                       f"Mensalidade do aluno {pag.get('aluno')}: status {status}.",
                       'pagamento', None)

        return Resultado(dados={'status': status, 'mudou': mudou})
    except ErroDominio:
        raise
    except Exception:
        logger.exception("Erro ao atualizar status do pagamento %s", payment_id)
        raise ErroDominio("Nao foi possivel atualizar o status do pagamento agora.", status=400)
