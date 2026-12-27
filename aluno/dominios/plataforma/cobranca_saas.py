"""Cobrança SaaS: a mensalidade do sistema paga pela academia.

Preços fechados por Jonathan em 2026-12-27 (Essencial 149,
Profissional 249, Premium 449; implantação 499/799/1199), com
valor ajustável pelo dono por academia. O Pix usa a conta
Mercado Pago da plataforma (credenciais de ambiente existentes)
e o mesmo webhook dos alunos, separado pela referência
``erpway-saas-v1-...``. Baixa é idempotente: webhook repetido
não estende o período duas vezes. Atraso tem 7 dias de carência;
depois, somente leitura igual ao trial vencido.
"""

import logging
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone

from ..core import base, schema
from ..core.servicos import ErroDominio, Resultado
from ..pagamentos import pix as pix_mod
from . import plataforma

logger = logging.getLogger(__name__)

TABELAS = ("plataforma_assinatura_saas", "plataforma_cobranca_saas")
PREFIXO_REFERENCIA = "erpway-saas-v1-"
_RE_REFERENCIA = re.compile(
    r"^erpway-saas-v1-(\d+)-(\d+)-(\d+)$")


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def disponivel():
    return schema.estado_tabelas(_alias(), TABELAS) == schema.DISPONIVEL


def exigir_disponivel():
    if not disponivel():
        raise ErroDominio(
            "A cobrança da assinatura aguarda a migration 0017 "
            "ser aplicada no ritual de migrations. Nada foi gravado.",
            status=503)


def _decimal(valor, campo):
    try:
        numero = Decimal(str(valor).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ErroDominio(f"Confira o valor de {campo}.")
    if numero < 0 or numero > Decimal("100000"):
        raise ErroDominio(f"Confira o valor de {campo}.")
    return numero.quantize(Decimal("0.01"))


def referencia(academia_id, cobranca_id, valor):
    return (f"{PREFIXO_REFERENCIA}{int(academia_id)}-"
            f"{int(cobranca_id)}-{pix_mod.centavos(valor)}")


def interpretar_referencia(texto):
    casamento = _RE_REFERENCIA.match(str(texto or "").strip())
    if not casamento:
        return None
    academia, cobranca, centavos = casamento.groups()
    return {"academia_id": int(academia),
            "cobranca_id": int(cobranca),
            "valor": Decimal(centavos) / 100}


def assinatura_da_academia(academia_id):
    if not disponivel():
        return None
    from ...models_plataforma import AssinaturaSaaS
    try:
        return (AssinaturaSaaS.objects.using(_alias())
                .filter(academia_id=academia_id).first())
    except DatabaseError:
        return None


def cobrancas_da_academia(academia_id, limite=24):
    if not disponivel():
        return []
    from ...models_plataforma import CobrancaSaaS
    try:
        return list(CobrancaSaaS.objects.using(_alias())
                    .filter(academia_id=academia_id)[:limite])
    except DatabaseError:
        return []


def resumo(academia):
    """Estado da assinatura para telas do dono e do admin."""
    assinatura = assinatura_da_academia(academia.pk)
    # Sem assinatura salva, o formulario ja nasce com os valores da
    # tabela do plano atual da academia; com assinatura salva, os
    # valores dela (que podem ter desconto) nao sao sobrescritos.
    # Trocar o plano no select preenche os valores do novo plano
    # (dono.js); so o dia de vencimento e preenchido a mao.
    plano_atual = (
        assinatura.plano_saas if assinatura else academia.plano_saas)
    mensal_padrao, implantacao_padrao = plataforma.precos_plano_saas(
        plano_atual)
    return {
        "disponivel": disponivel(),
        "assinatura": assinatura,
        "planos_precos": [
            {"nome": nome,
             "mensalidade": precos["mensalidade"],
             "implantacao": precos["implantacao"]}
            for nome, precos in plataforma.PRECOS_PLANO_SAAS.items()],
        "valor_mensal_inicial": (
            assinatura.valor_mensal if assinatura else mensal_padrao),
        "valor_implantacao_inicial": (
            assinatura.valor_implantacao if assinatura
            else implantacao_padrao),
        "cobrancas": cobrancas_da_academia(academia.pk),
        "pendente": next(
            (c for c in cobrancas_da_academia(academia.pk)
             if c.status == "pendente"), None),
    }


def resumo_plataforma():
    """Resumo real da cobrança SaaS para o card do painel do dono.

    Só números do banco: academias com assinatura, cobranças
    pendentes (valor a receber) e pagas no mês atual. Sem a
    migration 0017, disponivel=False e nenhum valor inventado.
    """
    vazio = {
        "disponivel": False,
        "academias_com_assinatura": 0,
        "pendentes": 0,
        "valor_a_receber": Decimal("0.00"),
        "pagas_no_mes": 0,
        "valor_recebido_no_mes": Decimal("0.00"),
    }
    if not disponivel():
        return vazio
    from django.db.models import Count, Sum

    from ...models_plataforma import AssinaturaSaaS, CobrancaSaaS

    try:
        agora = timezone.localtime()
        pendentes = CobrancaSaaS.objects.using(_alias()).filter(
            status=CobrancaSaaS.Status.PENDENTE).aggregate(
                total=Count("id"), valor=Sum("valor"))
        pagas = CobrancaSaaS.objects.using(_alias()).filter(
            status=CobrancaSaaS.Status.PAGA,
            pago_em__year=agora.year,
            pago_em__month=agora.month).aggregate(
                total=Count("id"), valor=Sum("valor"))
        return {
            "disponivel": True,
            "academias_com_assinatura": (
                AssinaturaSaaS.objects.using(_alias()).count()),
            "pendentes": pendentes["total"] or 0,
            "valor_a_receber": (
                pendentes["valor"] or Decimal("0.00")),
            "pagas_no_mes": pagas["total"] or 0,
            "valor_recebido_no_mes": (
                pagas["valor"] or Decimal("0.00")),
        }
    except DatabaseError:
        return vazio


def _auditar(acao, academia, ator, detalhes):
    from ...models_plataforma import AuditoriaPlataforma
    try:
        AuditoriaPlataforma.registrar(
            acao, academia=academia, ator=ator,
            entidade="assinatura_saas", entidade_id=academia.pk,
            detalhes=detalhes,
            ator_rotulo=getattr(ator, "username", "") or "sistema")
    except Exception:
        logger.exception("Falha ao auditar %s", acao)


def salvar_assinatura(academia, dados, ator):
    """Dono cria/ajusta a assinatura da academia (valor editável)."""
    exigir_disponivel()
    from ...models_plataforma import AssinaturaSaaS

    plano = (dados.get("plano_saas") or academia.plano_saas
             or "Essencial").strip().title()
    mensal_padrao, implantacao_padrao = plataforma.precos_plano_saas(plano)
    if mensal_padrao is None:
        raise ErroDominio("Plano SaaS desconhecido.")
    valor_mensal = _decimal(
        dados.get("valor_mensal") or mensal_padrao, "mensalidade")
    if valor_mensal <= 0:
        raise ErroDominio("A mensalidade precisa ser maior que zero.")
    valor_implantacao = _decimal(
        dados.get("valor_implantacao")
        if dados.get("valor_implantacao") not in (None, "")
        else implantacao_padrao, "implantação")
    try:
        dia = int(dados.get("dia_vencimento") or 10)
    except (TypeError, ValueError):
        raise ErroDominio("Confira o dia de vencimento (1 a 28).")
    if not 1 <= dia <= 28:
        raise ErroDominio("Confira o dia de vencimento (1 a 28).")
    with transaction.atomic(using=_alias()):
        assinatura, criada = AssinaturaSaaS.objects.using(
            _alias()).update_or_create(
                academia=academia,
                defaults={
                    "plano_saas": plano,
                    "valor_mensal": valor_mensal,
                    "valor_implantacao": valor_implantacao,
                    "dia_vencimento": dia,
                    "status": AssinaturaSaaS.Status.ATIVA,
                })
        if academia.plano_saas != plano:
            academia.plano_saas = plano
            academia.save(update_fields=["plano_saas"])
    _auditar("assinatura_saas_salva", academia, ator, {
        "plano": plano, "valor_mensal": str(valor_mensal),
        "valor_implantacao": str(valor_implantacao),
        "dia_vencimento": dia, "criada": criada})
    return Resultado(
        dados={"assinatura": assinatura},
        mensagem=(f"Assinatura {plano} salva: "
                  f"R$ {base.formatar_brl(valor_mensal)}/mês, "
                  f"implantação R$ "
                  f"{base.formatar_brl(valor_implantacao)}."))


def _proximo_periodo(assinatura, agora):
    inicio = assinatura.periodo_termina_em
    if inicio is None or inicio < agora:
        inicio = agora
    return inicio, inicio + timedelta(days=30)


def gerar_cobranca(academia, tipo, ator):
    """Dono gera a cobrança pendente (mensalidade ou implantação)."""
    exigir_disponivel()
    from ...models_plataforma import CobrancaSaaS

    assinatura = assinatura_da_academia(academia.pk)
    if assinatura is None:
        raise ErroDominio(
            "Salve a assinatura da academia antes de gerar cobrança.")
    agora = timezone.now()
    if tipo == CobrancaSaaS.Tipo.IMPLANTACAO:
        if assinatura.valor_implantacao <= 0:
            raise ErroDominio("Implantação zerada nesta academia.")
        if assinatura.implantacao_paga_em:
            raise ErroDominio("A implantação já consta como paga.")
        valor = assinatura.valor_implantacao
        competencia = "implantacao"
        periodo_inicio = periodo_fim = None
    elif tipo == CobrancaSaaS.Tipo.MENSALIDADE:
        valor = assinatura.valor_mensal
        periodo_inicio, periodo_fim = _proximo_periodo(assinatura, agora)
        competencia = periodo_inicio.strftime("%Y%m")
    else:
        raise ErroDominio("Tipo de cobrança desconhecido.")
    with transaction.atomic(using=_alias()):
        existente = (CobrancaSaaS.objects.using(_alias())
                     .filter(assinatura=assinatura, tipo=tipo,
                             competencia=competencia,
                             status=CobrancaSaaS.Status.PENDENTE)
                     .first())
        if existente:
            return Resultado(
                dados={"cobranca": existente},
                mensagem="Já existe cobrança pendente deste tipo; "
                         "ela foi mantida, sem duplicar.")
        vencimento = date(
            agora.year, agora.month,
            min(assinatura.dia_vencimento, 28))
        if vencimento < agora.date():
            vencimento = agora.date()
        cobranca = CobrancaSaaS.objects.using(_alias()).create(
            academia=academia, assinatura=assinatura, tipo=tipo,
            competencia=competencia, valor=valor,
            vencimento=vencimento, periodo_inicio=periodo_inicio,
            periodo_fim=periodo_fim,
            referencia_externa="pendente")
        cobranca.referencia_externa = referencia(
            academia.pk, cobranca.pk, valor)
        cobranca.save(update_fields=["referencia_externa"])
    _auditar("cobranca_saas_gerada", academia, ator, {
        "tipo": tipo, "competencia": competencia,
        "valor": str(valor), "cobranca_id": cobranca.pk})
    rotulo = "Implantação" if tipo == "implantacao" else "Mensalidade"
    return Resultado(
        dados={"cobranca": cobranca},
        mensagem=(f"{rotulo} de R$ {base.formatar_brl(valor)} "
                  "gerada para a academia pagar por Pix."))


def _baixar(cobranca, ator=None, motivo="", mp_payment_id=None,
            status_aceitos=None):
    """Baixa idempotente: só a primeira confirmação estende."""
    from ...models_plataforma import Academia, CobrancaSaaS

    agora = timezone.now()
    with transaction.atomic(using=_alias()):
        atualizada = (CobrancaSaaS.objects.using(_alias())
                      .filter(pk=cobranca.pk,
                              status__in=status_aceitos or
                              (CobrancaSaaS.Status.PENDENTE,))
                      .update(
                          status=CobrancaSaaS.Status.PAGA,
                          pago_em=agora,
                          mp_payment_id=mp_payment_id
                          or cobranca.mp_payment_id,
                          baixa_manual_por=ator,
                          baixa_manual_motivo=motivo[:300]))
        if not atualizada:
            return False
        cobranca.refresh_from_db(using=_alias())
        assinatura = cobranca.assinatura
        if cobranca.tipo == CobrancaSaaS.Tipo.IMPLANTACAO:
            assinatura.implantacao_paga_em = agora
            assinatura.save(update_fields=["implantacao_paga_em"])
        elif cobranca.periodo_fim:
            atual = assinatura.periodo_termina_em
            if atual is None or cobranca.periodo_fim > atual:
                assinatura.periodo_termina_em = cobranca.periodo_fim
                assinatura.save(update_fields=["periodo_termina_em"])
        academia = cobranca.academia
        if academia.status == Academia.Status.TRIAL:
            academia.status = Academia.Status.ATIVA
            academia.save(update_fields=["status"])
    _auditar("cobranca_saas_paga", cobranca.academia, ator, {
        "tipo": cobranca.tipo, "valor": str(cobranca.valor),
        "cobranca_id": cobranca.pk,
        "baixa_manual": bool(motivo), "motivo": motivo[:300]})
    return True


def baixa_manual(academia, cobranca_id, ator, motivo):
    exigir_disponivel()
    from ...models_plataforma import CobrancaSaaS

    motivo = (motivo or "").strip()
    if not motivo:
        raise ErroDominio("Informe o motivo da baixa manual.")
    cobranca = (CobrancaSaaS.objects.using(_alias())
                .filter(pk=cobranca_id, academia_id=academia.pk)
                .first())
    if cobranca is None:
        raise ErroDominio("Cobrança não encontrada.", status=404)
    if cobranca.status == CobrancaSaaS.Status.PAGA:
        return Resultado(mensagem="Esta cobrança já estava paga.")
    if not _baixar(cobranca, ator=ator, motivo=motivo):
        return Resultado(mensagem="Esta cobrança já estava paga.")
    return Resultado(
        mensagem="Baixa manual registrada com auditoria.")


def gerar_pix(academia, cobranca_id, dados, ator):
    """Admin da academia gera o Pix da cobrança pendente dela."""
    exigir_disponivel()
    from ...models_plataforma import CobrancaSaaS

    cobranca = (CobrancaSaaS.objects.using(_alias())
                .filter(pk=cobranca_id, academia_id=academia.pk)
                .first())
    if cobranca is None:
        raise ErroDominio("Cobrança não encontrada.", status=404)
    if cobranca.status == CobrancaSaaS.Status.PAGA:
        raise ErroDominio("Esta cobrança já consta como paga.")
    if cobranca.status != CobrancaSaaS.Status.PENDENTE:
        raise ErroDominio("Esta cobrança não está pendente.")
    if cobranca.qr_code and cobranca.mp_payment_id:
        return Resultado(dados=_dados_pix(cobranca))
    email = ((dados.get("email") or academia.email_responsavel or "")
             .strip().lower())
    nome = ((dados.get("nome") or academia.nome_responsavel
             or academia.nome or "").strip())
    documento = re.sub(
        r"\D", "", dados.get("documento") or academia.documento or "")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ErroDominio("Confira o e-mail para gerar o Pix.")
    if len(documento) not in (11, 14):
        raise ErroDominio(
            "Confira o CPF/CNPJ para gerar o Pix "
            "(só números, 11 ou 14 dígitos).")
    partes = nome.split() or ["Academia"]
    payer = {"email": email, "first_name": partes[0],
             "identification": {
                 "type": "CPF" if len(documento) == 11 else "CNPJ",
                 "number": documento}}
    if len(partes) > 1:
        payer["last_name"] = " ".join(partes[1:])
    rotulo = ("Implantação" if cobranca.tipo == "implantacao"
              else "Mensalidade")
    pagamento_data = {
        "transaction_amount": float(cobranca.valor),
        "description": f"{rotulo} do sistema - {academia.nome}"[:120],
        "payment_method_id": "pix",
        "external_reference": cobranca.referencia_externa,
        "payer": payer,
    }
    url_notificacao = getattr(
        settings, "MERCADO_PAGO_NOTIFICATION_URL", "") or ""
    if url_notificacao.startswith("https://"):
        pagamento_data["notification_url"] = url_notificacao
    try:
        try:
            from mercadopago.config import RequestOptions
            opcoes = RequestOptions()
            opcoes.custom_headers = {
                "x-idempotency-key": pix_mod.chave_idempotencia(
                    cobranca.referencia_externa)}
            resposta = base.sdk.payment().create(pagamento_data, opcoes)
        except ImportError:
            resposta = base.sdk.payment().create(pagamento_data)
    except Exception:
        logger.exception(
            "Falha ao gerar Pix SaaS da academia %s", academia.pk)
        raise ErroDominio(
            "Não foi possível gerar o Pix agora. "
            "Tente de novo em alguns minutos.", status=502)
    pagamento = (resposta or {}).get("response") or {}
    transacao = ((pagamento.get("point_of_interaction") or {})
                 .get("transaction_data") or {})
    if not pagamento.get("id") or not transacao.get("qr_code"):
        raise ErroDominio(
            "O Mercado Pago não conseguiu gerar o Pix. Confira os "
            "dados e tente de novo em alguns minutos.")
    cobranca.mp_payment_id = str(pagamento["id"])
    cobranca.qr_code = transacao["qr_code"]
    cobranca.qr_code_base64 = transacao.get("qr_code_base64") or ""
    cobranca.save(update_fields=[
        "mp_payment_id", "qr_code", "qr_code_base64"])
    _auditar("cobranca_saas_pix_gerado", academia, ator, {
        "cobranca_id": cobranca.pk, "valor": str(cobranca.valor)})
    return Resultado(dados=_dados_pix(cobranca))


def _dados_pix(cobranca):
    return {
        "qr_code": cobranca.qr_code,
        "qr_code_base64": cobranca.qr_code_base64,
        "valor": float(cobranca.valor),
        "valor_fmt": base.formatar_brl(cobranca.valor),
        "mp_payment_id": cobranca.mp_payment_id,
        "cobranca_id": cobranca.pk,
    }


def processar_webhook(resposta, payment_id):
    """Confirmação SaaS vinda do webhook já verificado.

    Devolve Resultado, ou None se a referência não é SaaS (o
    fluxo de mensalidade do aluno segue). Valor divergente nunca
    baixa; repetição não estende de novo.
    """
    referencia_lida = interpretar_referencia(
        resposta.get("external_reference"))
    if referencia_lida is None:
        return None
    if not disponivel():
        logger.warning("Webhook SaaS antes da migration 0017")
        return Resultado(dados={"status": "ignored"})
    from ...models_plataforma import CobrancaSaaS

    cobranca = (CobrancaSaaS.objects.using(_alias())
                .filter(pk=referencia_lida["cobranca_id"],
                        academia_id=referencia_lida["academia_id"])
                .first())
    if cobranca is None:
        return Resultado(dados={"status": "ignored"})
    if pix_mod.centavos(resposta.get("transaction_amount")) != \
            pix_mod.centavos(cobranca.valor):
        logger.warning(
            "Webhook SaaS com valor divergente (cobranca %s)",
            cobranca.pk)
        return Resultado(dados={"status": "divergent"})
    status = pix_mod.normalizar_status(resposta.get("status"))
    # S02: o webhook so mexe na cobranca se for o pagamento que
    # geramos para ela (ou se nenhum foi gravado). Pagamento
    # diferente com a mesma referencia e divergencia auditada,
    # nunca cancela nem baixa por cima do esperado.
    esperado = str(cobranca.mp_payment_id or "")
    recebido = str(payment_id or "")
    if esperado and recebido and esperado != recebido:
        logger.warning(
            "Webhook SaaS de pagamento divergente (cobranca %s)",
            cobranca.pk)
        _auditar("cobranca_saas_webhook_divergente",
                 cobranca.academia, None, {
                     "cobranca_id": cobranca.pk,
                     "status_recebido": status})
        return Resultado(dados={"status": "divergent"})
    if pix_mod.eh_aprovado(status):
        # Aprovado sobre cancelada/expirada baixa e estende:
        # o dinheiro entrou, o periodo nao pode se perder.
        from ...models_plataforma import CobrancaSaaS as _C
        _baixar(cobranca, mp_payment_id=recebido,
                status_aceitos=(_C.Status.PENDENTE,
                                _C.Status.CANCELADA,
                                _C.Status.EXPIRADA))
    elif status in pix_mod.STATUS_CANCELADO + pix_mod.STATUS_EXPIRADO:
        (CobrancaSaaS.objects.using(_alias())
         .filter(pk=cobranca.pk, status=CobrancaSaaS.Status.PENDENTE)
         .update(status=CobrancaSaaS.Status.CANCELADA
                 if status in pix_mod.STATUS_CANCELADO
                 else CobrancaSaaS.Status.EXPIRADA))
    return Resultado(dados={"status": "updated"})
