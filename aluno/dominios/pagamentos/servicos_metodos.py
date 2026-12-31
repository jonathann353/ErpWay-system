"""Fluxo padrão das modalidades: autorizar, cobrar, cancelar.

Aluno escolhe o método e autoriza a recorrência uma vez; o
provedor cobra no vencimento e retenta em falha; falha avisa
aluno e admin; cancelamento pelo aluno ou pelo admin; cada ciclo
vira CobrancaAluno (recibo/histórico) e o admin acompanha a
inadimplência no Financeiro. Valor sempre do plano no servidor.
"""

import logging
import re
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone

from ..core import base
from ..core.base import nome_completo
from ..core.servicos import ErroDominio, Resultado
from . import gateway as gateway_mod
from . import metodos as metodos_mod
from . import pix as pix_mod
from .servicos import plano_atual_do_aluno
from .vencimento import (
    config_academia, dia_efetivo, inicio_assinatura_iso,
    proximo_vencimento)

logger = logging.getLogger(__name__)

MSG_0020 = ("Modalidades aguardam a migration 0020 ser aplicada. "
            "Nada foi cobrado.")


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def _modelos():
    from ...models_plataforma import AssinaturaAluno, CobrancaAluno
    return AssinaturaAluno, CobrancaAluno


# CobrancaAluno.status -> pagamentos.status (fonte do KPI
# Faturamento aprovado/pendente do admin). Recusada/cancelada
# nao entram no KPI; estornada sai da conta.
_STATUS_KPI = {"paga": "approved", "pendente": "pending",
               "estornada": "refunded"}


def _registrar_pagamento_kpi(cobranca, email=""):
    """Espelha a cobranca em ``pagamentos`` para o KPI do admin.

    O ciclo do cartao vivia so em CobrancaAluno e o saldo nao
    aparecia no Faturamento aprovado (Jonathan, 2026-12-30).
    Idempotente pelo id do pagamento no provedor
    (``mp_payment_id`` unico): repetir sincronizacao/webhook
    atualiza a mesma linha, nunca soma duas vezes. Falha do
    espelho nunca desfaz a cobranca ja feita: registra no log
    e a proxima sincronizacao espelha de novo.
    """
    status = _STATUS_KPI.get(cobranca.status)
    provedor_id = str(cobranca.provedor_id or "")
    if not status or not provedor_id:
        return False
    try:
        from ...models_espelho import PagamentoEspelho
        with transaction.atomic(using=_alias()):
            return _espelhar_pagamento_kpi(
                PagamentoEspelho, cobranca, status,
                provedor_id, email)
    except Exception:
        logger.exception(
            "Falha ao espelhar cobranca %s no KPI",
            cobranca.referencia_externa)
        return False


def _espelhar_pagamento_kpi(PagamentoEspelho, cobranca, status,
                        provedor_id, email):
    agora = timezone.now()
    pagamento, criada = PagamentoEspelho.objects.using(
        _alias()).get_or_create(
            mp_payment_id=provedor_id,
            defaults={
                "aluno_id": cobranca.cod_aluno,
                "academia_id": cobranca.academia_id,
                "email": email or "",
                "valor": cobranca.valor,
                "status": status,
                "criado_em": agora,
                "atualizado_em": agora,
                "data_pagamento": (
                    cobranca.pago_em or agora
                    if status == "approved" else None),
            })
    if not criada:
        campos = {
            "aluno_id": cobranca.cod_aluno,
            "academia_id": cobranca.academia_id,
            "valor": cobranca.valor,
            "status": status,
            "atualizado_em": agora,
            "data_pagamento": (
                cobranca.pago_em
                or pagamento.data_pagamento or agora
                if status == "approved" else None),
        }
        if email:
            campos["email"] = email
        PagamentoEspelho.objects.using(_alias()).filter(
            pk=pagamento.pk).update(**campos)
    return True


def reconciliar_kpi_cobrancas(academia_id):
    """Espelha no KPI cobrancas que nasceram antes do espelho.

    Ciclo pago antes da correcao do KPI (Jonathan, 2026-12-30,
    cobranca das 15h08) vivia so em CobrancaAluno: sincronizar
    de novo nao mudava o ciclo e o Faturamento aprovado ficava
    zerado. Reconciliar e idempotente pelo id do provedor e so
    grava o que falta ou diverge, entao pode rodar ao abrir a
    dashboard e no disparo sem somar duas vezes. Ciclo apenas
    agendado (pendente de assinatura, id de authorized payment,
    nao de pagamento) fica fora: entra quando virar pagamento
    real. Sem a tabela (pre-0020) nao quebra a tela.
    """
    if not academia_id:
        return 0
    _, CobrancaAluno = _modelos()
    try:
        cobrancas = list(
            CobrancaAluno.objects.using(_alias())
            .filter(academia_id=academia_id,
                    status__in=list(_STATUS_KPI))
            .exclude(provedor_id__isnull=True)
            .exclude(provedor_id="")
            .select_related("assinatura")
            .order_by("vencimento", "pk")[:1000])
    except DatabaseError:
        return 0
    cobrancas = [
        cobranca for cobranca in cobrancas
        if not (cobranca.status == "pendente"
                and cobranca.metodo == "cartao_recorrente"
                and str(cobranca.referencia_externa or "")
                .startswith("erpway-ciclo-")
                and not str(cobranca.referencia_externa or "")
                .startswith("erpway-ciclo-manual-"))]
    if not cobrancas:
        return 0
    try:
        from ...models_espelho import PagamentoEspelho
        existentes = {
            str(pag.mp_payment_id): pag
            for pag in PagamentoEspelho.objects.using(_alias())
            .filter(mp_payment_id__in=[
                str(cobranca.provedor_id)
                for cobranca in cobrancas])}
    except DatabaseError:
        # Tabela de pagamentos ainda nao existe neste banco:
        # dashboard/disparo seguem sem reconciliar.
        return 0
    except Exception:
        logger.exception(
            "Falha ao ler pagamentos para reconciliar o KPI "
            "da academia %s", academia_id)
        return 0
    espelhadas = 0
    for cobranca in cobrancas:
        status = _STATUS_KPI[cobranca.status]
        atual = existentes.get(str(cobranca.provedor_id))
        if atual is not None and atual.status == status \
                and Decimal(str(atual.valor or 0)) == \
                Decimal(str(cobranca.valor or 0)) \
                and atual.academia_id == cobranca.academia_id \
                and atual.aluno_id == cobranca.cod_aluno:
            continue
        email = (cobranca.assinatura.email_pagador
                 if cobranca.assinatura_id else "")
        if _registrar_pagamento_kpi(cobranca, email=email):
            espelhadas += 1
    return espelhadas


def _dados_aluno(cod_aluno):
    linha = base._linha("aluno", "cod_aluno", cod_aluno) or {}
    plano = plano_atual_do_aluno(cod_aluno)
    try:
        valor = Decimal(str(plano.get("valor_mensalidade"))).quantize(
            Decimal("0.01"))
    except Exception:
        valor = Decimal("0")
    if not plano.get("Cod_plano") or valor <= 0:
        raise ErroDominio(
            "Aluno sem plano/valor definido. Fale com a academia.")
    email = (linha.get("email") or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ErroDominio("Confira o e-mail do cadastro para pagar.")
    documento = re.sub(r"\D", "", str(
        linha.get("cpf") or linha.get("documento") or ""))
    return {
        "linha": linha, "valor": valor, "email": email,
        "nome": nome_completo(linha.get("nome"),
                              linha.get("sobrenome")) or "Aluno",
        "telefone": re.sub(
            r"\D", "", str(linha.get("telefone") or "")),
        "documento": documento,
        "documento_mp": {
            "type": "CNPJ" if len(documento) == 14 else "CPF",
            "number": documento},
    }


def _referencia(prefixo, academia_id, cod_aluno):
    return (f"erpway-{prefixo}-v1-{int(academia_id or 0)}-"
            f"{int(cod_aluno)}-{uuid.uuid4().hex[:12]}")


def _proximo_vencimento(dia, hoje=None, incluir_hoje=True):
    return proximo_vencimento(
        dia, hoje=hoje, incluir_hoje=incluir_hoje)


def _dia_do_aluno(contexto, aluno):
    """Dia efetivo: proprio do aluno ou padrao da academia.

    Nunca o dia que o cliente mandou no corpo: quem define o
    vencimento e a academia, no cadastro do aluno.
    """
    return dia_efetivo(
        aluno.get("linha") or {},
        config_academia(contexto.academia_id,
                        academia=contexto.academia))


def atualizar_dia_assinaturas(academia_id, cod_aluno, dia):
    """Assinatura viva acompanha o novo dia do aluno.

    Pix Automatico: o ciclo e enviado pelo sistema, entao a
    proxima cobranca recalcula ja (dia igual a hoje cobra
    hoje). Cartao recorrente ja autorizado: o Mercado Pago nao
    muda a data de assinatura autorizada (aceita o campo, mas
    nao altera), entao dia e proxima cobranca da assinatura
    continuam os do provedor -- a tela mostra a data real ja
    agendada e o dia novo do aluno vale ao reativar o cartao,
    sem fingir que a cobranca mudou de data.
    """
    AssinaturaAluno, _ = _modelos()
    try:
        vivas = list(AssinaturaAluno.objects.using(_alias())
                     .filter(academia_id=academia_id,
                             cod_aluno=cod_aluno)
                     .exclude(status="cancelada"))
    except DatabaseError:
        return 0
    alteradas = 0
    for assinatura in vivas:
        if assinatura.metodo != "pix_automatico":
            # Cartao ja autorizado cobra no dia contratado no
            # provedor; mexer aqui so criaria divergencia entre
            # a tela e a cobranca real.
            continue
        assinatura.dia_vencimento = dia
        assinatura.proxima_cobranca = _proximo_vencimento(dia)
        assinatura.save(using=_alias(), update_fields=[
            "dia_vencimento", "proxima_cobranca",
            "atualizado_em"])
        alteradas += 1
    return alteradas


# Prazo de vida da cobranca gerada: Pix e cartao pendente valem
# 30 minutos (contador na tela); boleto hibrido vale ate o fim
# do vencimento. Ao expirar, cancela no provedor e no registro
# (status expirada) -- lazy, ao abrir historico/pagamento, e
# pelo contador da tela chamando o cancelar. Sem migration:
# expira_em deriva de criado_em/vencimento, uma fonte so.
PRAZO_GERADO_MINUTOS = 30


def expira_em_cobranca(cobranca):
    """Quando a cobranca pendente deixa de valer (ou None)."""
    metodo = getattr(cobranca, "metodo", "")
    if metodo in ("pix_manual", "cartao_parcelado"):
        criado = getattr(cobranca, "criado_em", None)
        if criado is None:
            return None
        return criado + timedelta(minutes=PRAZO_GERADO_MINUTOS)
    if metodo in ("boleto_hibrido", "pix_automatico",
                  "cartao_recorrente"):
        vencimento = getattr(cobranca, "vencimento", None)
        if vencimento is None:
            return None
        fim = datetime.combine(vencimento, time(23, 59, 59))
        return timezone.make_aware(
            fim, timezone.get_current_timezone())
    return None


def _cancelar_no_provedor(cobranca, transporte=None):
    """Cancela a cobranca pendente no provedor dela.

    Mercado Pago: PUT cancelled nos ids. Asaas: DELETE da
    cobranca. PagBank/Pagar.me: cancela a charge guardada no
    id secundario. Stripe: expira a sessao de checkout.
    Link/checkout sem charge (parcelado hospedado) e banco
    direto fecham so no registro; webhook pago depois ainda
    baixa (dinheiro manda). Recusa do provedor sobe.
    """
    gateway = gateway_mod.gateway_da_academia(cobranca.academia_id)
    if gateway == "mercadopago":
        cliente = gateway_mod.cliente_mercadopago(
            cobranca.academia_id, transporte=transporte)
        for provedor_id in (cobranca.provedor_id,
                            cobranca.provedor_id_secundario):
            if provedor_id:
                cliente.cancelar_pagamento(provedor_id)
        return
    if gateway == "banco_direto" \
            or cobranca.metodo == "cartao_recorrente":
        # Recorrente cancela pela assinatura, nao pela cobranca
        # do ciclo; banco direto nao tem provedor para cancelar.
        return
    from . import adaptadores
    config = gateway_mod._config(cobranca.academia_id)
    token, _segredo, _origem = gateway_mod.credenciais(
        cobranca.academia_id)
    cliente = adaptadores.cliente_para(
        config, token, transporte=transporte)
    if cliente is None:
        return
    if gateway in ("pagbank", "pagarme"):
        charge_id = cobranca.provedor_id_secundario
        if not charge_id:
            return
        cliente.cancelar_pagamento(charge_id, cobranca.valor)
    elif cobranca.provedor_id:
        cliente.cancelar_pagamento(
            cobranca.provedor_id, cobranca.valor)


def cancelar_cobranca(contexto, cod_aluno, cobranca_id,
                      transporte=None, motivo="cancelada"):
    """Cancela cobranca pendente do proprio aluno (Pix/boleto/
    cartao): provedor primeiro, registro condicional depois,
    para baixa que chegou no meio nunca ser cancelada por cima.
    """
    contexto.exigir_escrita()
    _, CobrancaAluno = _modelos()
    try:
        cobranca = (CobrancaAluno.objects.using(_alias())
                    .filter(pk=cobranca_id,
                            academia_id=contexto.academia_id,
                            cod_aluno=cod_aluno).first())
    except (DatabaseError, ValueError, TypeError):
        cobranca = None
    if cobranca is None:
        raise ErroDominio("Cobrança não encontrada.", status=404)
    rotulo = cobranca.get_metodo_display()
    if cobranca.status in ("cancelada", "expirada"):
        return Resultado(
            dados={"status": cobranca.status,
                   "cobranca_id": cobranca.pk},
            mensagem=f"Esta cobrança ({rotulo}) já estava "
                     f"{cobranca.get_status_display().lower()}.")
    if cobranca.status != "pendente":
        raise ErroDominio(
            "Só é possível cancelar uma cobrança pendente. "
            "Pagamento já baixado não é cancelado.")
    _cancelar_no_provedor(cobranca, transporte=transporte)
    alteradas = CobrancaAluno.objects.using(_alias()).filter(
        pk=cobranca.pk, status="pendente").update(
            status=motivo, atualizado_em=timezone.now())
    if not alteradas:
        raise ErroDominio(
            "Esta cobrança acabou de ser baixada e não pode "
            "ser cancelada.")
    linha = base._linha("aluno", "cod_aluno", cod_aluno) or {}
    nome = nome_completo(linha.get("nome"),
                         linha.get("sobrenome")) or "Aluno"
    contexto.notificar_admin(
        "pagamento_cancelado",
        "Cobrança de mensalidade cancelada",
        f"{nome} cancelou a cobrança pendente ({rotulo}) de "
        f"R$ {cobranca.valor:.2f}.".replace(".", ","),
        "pagamento", None)
    return Resultado(
        dados={"status": motivo, "cobranca_id": cobranca.pk},
        mensagem=("Cobrança expirada e cancelada. Gere uma "
                  "nova quando quiser."
                  if motivo == "expirada" else
                  "Cobrança cancelada. Você pode gerar uma "
                  "nova quando quiser."))


def expirar_cobrancas_vencidas(academia_id, cod_aluno=None,
                               transporte=None, agora=None):
    """Expira pendentes vencidas: cancela provedor + registro.

    Chamado ao abrir historico/pagina de pagamento (lazy, sem
    job): cobranca vencida nunca aparece pagavel. Falha no
    provedor mantem pendente com ultimo_erro, sem fingir.
    """
    _, CobrancaAluno = _modelos()
    agora = agora or timezone.now()
    consulta = CobrancaAluno.objects.using(_alias()).filter(
        academia_id=academia_id, status="pendente")
    if cod_aluno is not None:
        consulta = consulta.filter(cod_aluno=cod_aluno)
    expiradas = 0
    try:
        pendentes = list(consulta[:100])
    except DatabaseError:
        return 0
    for cobranca in pendentes:
        expira = expira_em_cobranca(cobranca)
        if expira is None or expira > agora:
            continue
        try:
            _cancelar_no_provedor(cobranca, transporte=transporte)
        except Exception:
            logger.exception(
                "Falha ao expirar cobranca %s no provedor",
                cobranca.pk)
            CobrancaAluno.objects.using(_alias()).filter(
                pk=cobranca.pk, status="pendente").update(
                    ultimo_erro="expiracao aguardando provedor",
                    atualizado_em=timezone.now())
            continue
        alteradas = CobrancaAluno.objects.using(_alias()).filter(
            pk=cobranca.pk, status="pendente").update(
                status="expirada", atualizado_em=timezone.now())
        expiradas += int(bool(alteradas))
    return expiradas


def _avisar(contexto, cod_aluno, tipo, titulo, mensagem):
    contexto.notificar_admin(tipo, titulo, mensagem, "pagamento", None)
    if contexto.notificar is not None:
        try:
            contexto.notificar(
                [("aluno", cod_aluno)], tipo, titulo, mensagem,
                "pagamento", None)
        except Exception:
            logger.exception("Falha ao avisar aluno %s", cod_aluno)


def _assinatura_viva(academia_id, cod_aluno, metodo):
    AssinaturaAluno, _ = _modelos()
    return (AssinaturaAluno.objects.using(_alias())
            .filter(academia_id=academia_id, cod_aluno=cod_aluno,
                    metodo=metodo)
            .exclude(status="cancelada").first())


def autorizar_cartao_recorrente(contexto, cod_aluno, dados,
                                transporte=None):
    contexto.exigir_escrita()
    academia_id = contexto.academia_id
    gateway_mod.exigir_metodo(academia_id, "cartao_recorrente")
    token = (dados.get("card_token_id") or "").strip()
    if not token:
        raise ErroDominio(
            "Confira os dados do cartão e tente de novo.")
    aluno = _dados_aluno(cod_aluno)
    AssinaturaAluno, _ = _modelos()
    try:
        existente = _assinatura_viva(
            academia_id, cod_aluno, "cartao_recorrente")
    except DatabaseError:
        raise ErroDominio(MSG_0020, status=503)
    if existente:
        raise ErroDominio(
            "Você já tem cartão recorrente ativo. Cancele o atual "
            "antes de cadastrar outro.")
    # Assinaturas do Mercado Pago nao emite credencial de
    # teste: com TEST- o /preapproval responde "Resource not
    # found". Teste usa credenciais de producao da conta
    # vendedora de teste e e-mail do comprador de teste.
    _token_conta, _segredo, _origem = gateway_mod.credenciais(
        academia_id)
    if (_token_conta or "").startswith("TEST-"):
        raise ErroDominio(
            "Cartão recorrente em teste não usa credencial "
            "TEST-: o Mercado Pago não emite credencial de "
            "teste para Assinaturas. A academia precisa "
            "conectar, em Financeiro, as credenciais de "
            "produção da conta vendedora de teste (Access "
            "Token e Public Key dela) e o e-mail do aluno "
            "deve ser o do comprador de teste. Nada foi "
            "cobrado.", status=403)
    dia = _dia_do_aluno(contexto, aluno)
    vencimento = _proximo_vencimento(dia)
    referencia = _referencia("assin", academia_id, cod_aluno)
    cliente = gateway_mod.cliente_mercadopago(
        academia_id, transporte=transporte)
    bandeira = str(dados.get("payment_method_id") or "")[:40]
    final = str(dados.get("cartao_final") or "")[-4:]
    if not final:
        try:
            info = cliente.consultar_token_cartao(token)
            final = str(info.get("last_four_digits") or "")[-4:]
            bandeira = bandeira or str(
                (info.get("payment_method") or {}).get("id")
                or info.get("payment_method_id") or "")[:40]
        except Exception:
            pass  # mascara e conforto; nao bloqueia autorizacao
    try:
        resposta = cliente.criar_assinatura_cartao(
            valor=aluno["valor"], email=aluno["email"],
            card_token_id=token, referencia=referencia,
            descricao=f"Mensalidade {aluno['nome']}",
            inicio=inicio_assinatura_iso(vencimento),
            notification_url=metodos_mod.url_notificacao(),
            back_url=metodos_mod.url_retorno())
    except ErroDominio as erro:
        if "start_date" in erro.mensagem.lower():
            raise ErroDominio(
                "O provedor recusou a data da primeira "
                "cobrança do cartão recorrente. Tente de novo; "
                "nada foi cobrado.", status=502)
        if "resource not found" in erro.mensagem.lower():
            raise ErroDominio(
                "O Mercado Pago não encontrou a conta do "
                "pagador para a assinatura: em teste, vendedor "
                "e comprador precisam ser contas de teste do "
                "mesmo país, com credenciais de produção da "
                "conta vendedora de teste e o e-mail do aluno "
                "igual ao do comprador de teste. Nada foi "
                "cobrado.", status=502)
        raise
    status_mp = str(resposta.get("status") or "").lower()
    status = ("ativa" if status_mp in ("authorized", "active")
              else "pendente_autorizacao")
    try:
        campos = dict(
            academia_id=academia_id, cod_aluno=cod_aluno,
            metodo="cartao_recorrente", status=status,
            valor=aluno["valor"], dia_vencimento=dia,
            provedor_id=str(resposta.get("id") or ""),
            referencia_externa=referencia,
            email_pagador=aluno["email"],
            cartao_bandeira=bandeira, cartao_final=final,
            proxima_cobranca=vencimento)
        try:
            with transaction.atomic(using=_alias()):
                assinatura = AssinaturaAluno.objects.using(
                    _alias()).create(**campos)
        except DatabaseError:
            # Pre-0021: sem mascara do cartao, assinatura segue.
            campos.pop("cartao_bandeira"); campos.pop("cartao_final")
            with transaction.atomic(using=_alias()):
                assinatura = AssinaturaAluno.objects.using(
                    _alias()).create(**campos)
    except DatabaseError:
        # Assinatura nasceu no provedor: cancela para nao cobrar
        # sem registro local (nunca cobra no escuro).
        try:
            cliente.cancelar_assinatura(resposta.get("id"))
        except Exception:
            logger.exception("Falha ao desfazer preapproval orfa")
        raise ErroDominio(MSG_0020, status=503)
    _avisar(contexto, cod_aluno, "assinatura_ativada",
            "Cartão recorrente ativado",
            f"{aluno['nome']}: mensalidade no cartão todo mês, "
            f"próxima cobrança em {vencimento:%d/%m/%Y}.")
    return Resultado(dados={
        "assinatura_id": assinatura.pk, "status": status,
        "proxima_cobranca": vencimento.isoformat()},
        mensagem="Cartão recorrente ativado. A cobrança é "
                 "automática no vencimento; você pode cancelar "
                 "quando quiser.")


def autorizar_pix_automatico(contexto, cod_aluno, dados,
                             transporte=None):
    contexto.exigir_escrita()
    academia_id = contexto.academia_id
    gateway_mod.exigir_metodo(academia_id, "pix_automatico")
    aluno = _dados_aluno(cod_aluno)
    if len(aluno["documento"]) != 11:
        raise ErroDominio(
            "Pix Automático precisa do CPF do aluno no cadastro.")
    AssinaturaAluno, _ = _modelos()
    try:
        existente = _assinatura_viva(
            academia_id, cod_aluno, "pix_automatico")
    except DatabaseError:
        raise ErroDominio(MSG_0020, status=503)
    if existente:
        raise ErroDominio(
            "Você já tem Pix Automático em andamento. Cancele o "
            "atual antes de autorizar outro.")
    dia = _dia_do_aluno(contexto, aluno)
    vencimento = _proximo_vencimento(dia)
    referencia = _referencia("pixauto", academia_id, cod_aluno)
    cliente, chave = gateway_mod.cliente_pix_automatico(
        academia_id, transporte=transporte)
    resposta = cliente.criar_recorrencia(
        contrato=referencia[-35:], objeto="Mensalidade academia",
        devedor_cpf=aluno["documento"], devedor_nome=aluno["nome"],
        data_inicial=vencimento.isoformat(), valor=aluno["valor"],
        chave_pix=chave)
    dados_qr = resposta.get("dadosQR") or {}
    qr = (dados_qr.get("pixCopiaECola") or resposta.get("qr_code")
          or "")
    status_psp = str(resposta.get("status") or "").upper()
    status = "ativa" if status_psp == "APROVADA" \
        else "pendente_autorizacao"
    try:
        assinatura = AssinaturaAluno.objects.using(_alias()).create(
            academia_id=academia_id, cod_aluno=cod_aluno,
            metodo="pix_automatico", status=status,
            valor=aluno["valor"], dia_vencimento=dia,
            provedor_id=str(resposta.get("idRec") or ""),
            referencia_externa=referencia,
            email_pagador=aluno["email"], autorizacao_qr=qr,
            proxima_cobranca=vencimento)
    except DatabaseError:
        raise ErroDominio(MSG_0020, status=503)
    return Resultado(dados={
        "assinatura_id": assinatura.pk, "status": status,
        "qr_code": qr,
        "proxima_cobranca": vencimento.isoformat()},
        mensagem="Autorize o Pix Automático no app do seu banco "
                 "com o QR/código exibido. Depois disso a "
                 "mensalidade debita sozinha no vencimento.")


def cancelar_assinatura(contexto, cod_aluno, assinatura_id,
                        transporte=None):
    contexto.exigir_escrita()
    AssinaturaAluno, _ = _modelos()
    try:
        assinatura = (AssinaturaAluno.objects.using(_alias())
                      .filter(pk=assinatura_id,
                              academia_id=contexto.academia_id,
                              cod_aluno=cod_aluno).first())
    except DatabaseError:
        raise ErroDominio(MSG_0020, status=503)
    if assinatura is None:
        raise ErroDominio("Assinatura não encontrada.", status=404)
    if assinatura.status == "cancelada":
        return Resultado(mensagem="Esta assinatura já estava "
                                  "cancelada.")
    if assinatura.provedor_id:
        gateway = gateway_mod.gateway_da_academia(
            contexto.academia_id)
        if assinatura.metodo != "cartao_recorrente":
            cliente, _chave = gateway_mod.cliente_pix_automatico(
                contexto.academia_id, transporte=transporte)
            cliente.cancelar_recorrencia(assinatura.provedor_id)
        elif gateway == "mercadopago":
            cliente = gateway_mod.cliente_mercadopago(
                contexto.academia_id, transporte=transporte)
            cliente.cancelar_assinatura(assinatura.provedor_id)
        elif assinatura.provedor_id.startswith(
                ("pl_", "cs_")) and gateway in (
                "pagarme", "stripe"):
            # Link/sessao ainda sem assinatura criada no
            # provedor: nada recorrente para cancelar la; o
            # registro local fecha e nenhum ciclo nasce.
            pass
        else:
            from . import adaptadores
            config = gateway_mod._config(contexto.academia_id)
            token, _s, _o = gateway_mod.credenciais(
                contexto.academia_id)
            cliente = adaptadores.cliente_para(
                config, token, transporte=transporte)
            if cliente is not None and hasattr(
                    cliente, "cancelar_assinatura"):
                cliente.cancelar_assinatura(
                    assinatura.provedor_id)
    assinatura.status = "cancelada"
    assinatura.cancelada_em = timezone.now()
    assinatura.save(using=_alias(), update_fields=[
        "status", "cancelada_em", "atualizado_em"])
    _avisar(contexto, cod_aluno, "assinatura_cancelada",
            "Recorrência cancelada",
            f"Aluno {cod_aluno} cancelou a recorrência "
            f"({assinatura.get_metodo_display()}).")
    return Resultado(mensagem="Recorrência cancelada. Nenhuma "
                              "nova cobrança automática será feita.")


def _registrar_cobranca(contexto, cod_aluno, metodo, valor,
                        vencimento, referencia, resposta,
                        parcelas=1, secundario="", boleto_url="",
                        codigo_barras="", qr_code="",
                        qr_base64="", status="pendente"):
    _, CobrancaAluno = _modelos()
    try:
        return CobrancaAluno.objects.using(_alias()).create(
            academia_id=contexto.academia_id, cod_aluno=cod_aluno,
            metodo=metodo, competencia=pix_mod.competencia_atual(),
            valor=valor, vencimento=vencimento, status=status,
            provedor_id=str(resposta.get("id") or "") or None,
            provedor_id_secundario=secundario,
            referencia_externa=referencia, parcelas=parcelas,
            boleto_url=boleto_url, codigo_barras=codigo_barras,
            qr_code=qr_code, qr_code_base64=qr_base64,
            pago_em=timezone.now() if status == "paga" else None)
    except DatabaseError:
        raise ErroDominio(MSG_0020, status=503)


def _status_cobranca(status_mp):
    return {"approved": "paga", "pending": "pendente",
            "in_process": "pendente", "rejected": "recusada",
            "cancelled": "cancelada", "canceled": "cancelada",
            "refunded": "estornada",
            "charged_back": "estornada"}.get(
                str(status_mp or "").lower(), "pendente")


def pagar_cartao_parcelado(contexto, cod_aluno, dados,
                           transporte=None):
    contexto.exigir_escrita()
    academia_id = contexto.academia_id
    gateway_mod.exigir_metodo(academia_id, "cartao_parcelado")
    token = (dados.get("card_token_id") or "").strip()
    metodo_id = (dados.get("payment_method_id") or "").strip()
    try:
        parcelas = int(dados.get("parcelas") or 1)
    except (TypeError, ValueError):
        parcelas = 0
    if not token or not metodo_id or not 1 <= parcelas <= 12:
        raise ErroDominio(
            "Confira o cartão e o número de parcelas (1 a 12).")
    aluno = _dados_aluno(cod_aluno)
    referencia = _referencia("parcelado", academia_id, cod_aluno)
    cliente = gateway_mod.cliente_mercadopago(
        academia_id, transporte=transporte)
    resposta = cliente.pagar_cartao(
        valor=aluno["valor"], parcelas=parcelas, token=token,
        payment_method_id=metodo_id,
        issuer_id=dados.get("issuer_id"), email=aluno["email"],
        documento=aluno["documento_mp"], referencia=referencia,
        descricao=f"Mensalidade {aluno['nome']}",
        notification_url=metodos_mod.url_notificacao())
    status = _status_cobranca(resposta.get("status"))
    cobranca = _registrar_cobranca(
        contexto, cod_aluno, "cartao_parcelado", aluno["valor"],
        timezone.localdate(), referencia, resposta,
        parcelas=parcelas, status=status)
    if status == "paga":
        _avisar(contexto, cod_aluno, "pagamento_aprovado",
                "Pagamento aprovado",
                f"{aluno['nome']} pagou a mensalidade no cartão "
                f"em {parcelas}x.")
    elif status == "recusada":
        _avisar(contexto, cod_aluno, "pagamento_recusado",
                "Pagamento recusado",
                f"{aluno['nome']}: cartão recusado pelo provedor. "
                "Tente outro cartão ou método.")
    expira = expira_em_cobranca(cobranca) \
        if status == "pendente" else None
    return Resultado(dados={
        "cobranca_id": cobranca.pk, "status": status,
        "parcelas": parcelas,
        "expira_em": expira.isoformat() if expira else None},
        mensagem=("Pagamento aprovado." if status == "paga"
                  else "Pagamento em processamento/recusado: "
                       "confira o histórico."))


def emitir_boleto_hibrido(contexto, cod_aluno, dados,
                          transporte=None):
    """Boleto + QR Pix da mesma cobrança; paga um, cancela outro."""
    contexto.exigir_escrita()
    academia_id = contexto.academia_id
    gateway_mod.exigir_metodo(academia_id, "boleto_hibrido")
    aluno = _dados_aluno(cod_aluno)
    endereco = {
        "zip_code": re.sub(r"\D", "", dados.get("cep") or ""),
        "street_name": (dados.get("rua") or "").strip(),
        "street_number": (dados.get("numero") or "").strip(),
        "neighborhood": (dados.get("bairro") or "").strip(),
        "city": (dados.get("cidade") or "").strip(),
        "federal_unit": (dados.get("uf") or "").strip().upper(),
    }
    if len(endereco["zip_code"]) != 8 or not all(endereco.values()):
        raise ErroDominio(
            "Boleto precisa do endereço completo (CEP, rua, "
            "número, bairro, cidade e UF).")
    partes = aluno["nome"].split(" ", 1)
    vencimento = _proximo_vencimento(_dia_do_aluno(contexto, aluno))
    referencia = _referencia("boleto", academia_id, cod_aluno)
    cliente = gateway_mod.cliente_mercadopago(
        academia_id, transporte=transporte)
    boleto = cliente.emitir_boleto(
        valor=aluno["valor"], email=aluno["email"],
        nome=partes[0], sobrenome=partes[1] if len(partes) > 1 else "-",
        documento=aluno["documento_mp"], endereco=endereco,
        referencia=referencia,
        descricao=f"Mensalidade {aluno['nome']}",
        vencimento_iso=f"{vencimento.isoformat()}T23:59:59.000-03:00",
        notification_url=metodos_mod.url_notificacao())
    try:
        pix_resp = cliente.emitir_pix(
            valor=aluno["valor"], email=aluno["email"],
            documento=aluno["documento_mp"], referencia=referencia,
            descricao=f"Mensalidade {aluno['nome']}",
            vencimento_iso=f"{vencimento.isoformat()}T23:59:59.000-03:00",
            notification_url=metodos_mod.url_notificacao())
    except ErroDominio:
        # Hibrido sem QR nao e hibrido: desfaz o boleto.
        try:
            cliente.cancelar_pagamento(boleto.get("id"))
        except Exception:
            logger.exception("Falha ao desfazer boleto sem Pix")
        raise
    transacao = ((pix_resp.get("point_of_interaction") or {})
                 .get("transaction_data") or {})
    detalhes = boleto.get("transaction_details") or {}
    cobranca = _registrar_cobranca(
        contexto, cod_aluno, "boleto_hibrido", aluno["valor"],
        vencimento, referencia, boleto,
        secundario=str(pix_resp.get("id") or ""),
        boleto_url=(boleto.get("external_resource_url")
                    or transacao.get("ticket_url") or ""),
        codigo_barras=str(detalhes.get("barcode") or
                          (boleto.get("barcode") or {}).get(
                              "content") or ""),
        qr_code=transacao.get("qr_code") or "",
        qr_base64=transacao.get("qr_code_base64") or "")
    return Resultado(dados={
        "cobranca_id": cobranca.pk, "status": "pendente",
        "boleto_url": cobranca.boleto_url,
        "codigo_barras": cobranca.codigo_barras,
        "qr_code": cobranca.qr_code,
        "qr_code_base64": cobranca.qr_code_base64,
        "vencimento": vencimento.isoformat(),
        "expira_em": expira_em_cobranca(cobranca).isoformat()},
        mensagem="Boleto híbrido emitido: pague pelo boleto ou "
                 "pelo QR Pix. Pagando um, o outro é cancelado.")


def baixa_manual(contexto, cod_aluno, dados):
    contexto.exigir_escrita()
    gateway_mod.exigir_metodo(contexto.academia_id, "baixa_manual")
    aluno = _dados_aluno(cod_aluno)
    referencia = _referencia("manual", contexto.academia_id,
                             cod_aluno)
    cobranca = _registrar_cobranca(
        contexto, cod_aluno, "baixa_manual", aluno["valor"],
        timezone.localdate(), referencia, {}, status="paga")
    cobranca.baixa_manual_por_id = contexto.usuario_id
    cobranca.save(using=_alias(), update_fields=[
        "baixa_manual_por", "atualizado_em"])
    _avisar(contexto, cod_aluno, "pagamento_aprovado",
            "Baixa manual registrada",
            f"{aluno['nome']}: mensalidade baixada na recepção.")
    return Resultado(dados={"cobranca_id": cobranca.pk,
                            "status": "paga"},
                     mensagem="Baixa manual registrada.")


def cancelar_cobranca_pix(contexto, cod_aluno, cobranca_id=None):
    """Cancela o Pix pendente do proprio aluno (banco direto).

    Pix de banco direto/outro gateway nao tem mp_payment_id:
    mora em CobrancaAluno. Sem id informado, cancela a
    cobranca Pix pendente mais recente deste aluno nesta
    academia (app antigo mandava mp_payment_id vazio e o
    cancelamento nunca acontecia). Cobranca de outro aluno
    ou de outra academia nao existe para este pedido.
    """
    contexto.exigir_escrita()
    _, CobrancaAluno = _modelos()
    consulta = CobrancaAluno.objects.using(_alias()).filter(
        academia_id=contexto.academia_id, cod_aluno=cod_aluno,
        metodo="pix_manual")
    try:
        cobranca = (consulta.filter(pk=cobranca_id).first()
                    if cobranca_id else
                    consulta.filter(status="pendente").first())
    except (DatabaseError, ValueError, TypeError):
        cobranca = None
    if cobranca is None:
        raise ErroDominio("Pix não encontrado.", status=404)
    if cobranca.status == "cancelada":
        return Resultado(
            dados={"status": "cancelada",
                   "cobranca_id": cobranca.pk},
            mensagem="Este Pix já estava cancelado.")
    if cobranca.status != "pendente":
        raise ErroDominio(
            "Só é possível cancelar um Pix pendente. "
            "Pagamento já baixado não é cancelado.")
    # Atualizacao condicional: se a baixa (webhook/conferencia)
    # chegou no meio, nao cancela por cima dela.
    alteradas = CobrancaAluno.objects.using(_alias()).filter(
        pk=cobranca.pk, status="pendente").update(
            status="cancelada", atualizado_em=timezone.now())
    if not alteradas:
        raise ErroDominio(
            "Este Pix acabou de ser baixado e não pode ser "
            "cancelado.")
    linha = base._linha("aluno", "cod_aluno", cod_aluno) or {}
    nome = nome_completo(linha.get("nome"),
                         linha.get("sobrenome")) or "Aluno"
    contexto.notificar_admin(
        "pagamento_pix_cancelado",
        "Pix de mensalidade cancelado",
        f"{nome} cancelou o Pix pendente de "
        f"R$ {cobranca.valor:.2f}.".replace(".", ","),
        "pagamento", None)
    return Resultado(
        dados={"status": "cancelada", "cobranca_id": cobranca.pk},
        mensagem="Pix cancelado. Você pode gerar um novo "
                 "quando quiser.")


def historico_aluno(academia_id, cod_aluno):
    # Vencida nao aparece pagavel: expira (provedor+registro)
    # antes de listar, sem depender de job agendado.
    expirar_cobrancas_vencidas(academia_id, cod_aluno)
    AssinaturaAluno, CobrancaAluno = _modelos()
    try:
        assinaturas = list(
            AssinaturaAluno.objects.using(_alias())
            .filter(academia_id=academia_id, cod_aluno=cod_aluno))
        cobrancas = list(
            CobrancaAluno.objects.using(_alias())
            .filter(academia_id=academia_id, cod_aluno=cod_aluno)
            [:50])
    except DatabaseError:
        try:
            assinaturas = list(
                AssinaturaAluno.objects.using(_alias())
                .defer("cartao_bandeira", "cartao_final")
                .filter(academia_id=academia_id, cod_aluno=cod_aluno))
            cobrancas = list(
                CobrancaAluno.objects.using(_alias())
                .filter(academia_id=academia_id, cod_aluno=cod_aluno)
                [:50])
            for assinatura in assinaturas:
                assinatura.cartao_bandeira = ""
                assinatura.cartao_final = ""
            return {"assinaturas": assinaturas, "cobrancas": cobrancas,
                    "aguarda_0020": False}
        except DatabaseError:
            return {"assinaturas": [], "cobrancas": [],
                    "aguarda_0020": True}
    return {"assinaturas": assinaturas, "cobrancas": cobrancas,
            "aguarda_0020": False}


def inadimplencia(academia_id):
    """Admin: cobranças vencidas/pendentes e recorrências falhas."""
    AssinaturaAluno, CobrancaAluno = _modelos()
    hoje = timezone.localdate()
    try:
        cobrancas = list(
            CobrancaAluno.objects.using(_alias())
            .filter(academia_id=academia_id, status="pendente",
                    vencimento__lt=hoje).order_by("vencimento")[:100])
        assinaturas = list(
            AssinaturaAluno.objects.using(_alias())
            .filter(academia_id=academia_id,
                    status__in=["inadimplente", "pausada"]))
    except DatabaseError:
        return {"cobrancas": [], "assinaturas": [],
                "aguarda_0020": True}
    return {"cobrancas": cobrancas, "assinaturas": assinaturas,
            "aguarda_0020": False}


def processar_evento_cobranca(resposta_mp, payment_id,
                              transporte=None):
    """Webhook de pagamento das modalidades; None se não for nosso.

    Confere valor no provedor (resposta já consultada), baixa
    idempotente e, no boleto híbrido, cancela o gêmeo pendente.
    """
    _, CobrancaAluno = _modelos()
    try:
        cobranca = (CobrancaAluno.objects.using(_alias())
                    .filter(provedor_id=str(payment_id)).first()
                    or CobrancaAluno.objects.using(_alias())
                    .filter(provedor_id_secundario=str(payment_id))
                    .first())
    except DatabaseError:
        return None
    if cobranca is None:
        return None
    if pix_mod.centavos(resposta_mp.get("transaction_amount")) \
            != pix_mod.centavos(cobranca.valor):
        cobranca.ultimo_erro = "valor divergente no webhook"
        cobranca.save(using=_alias(), update_fields=[
            "ultimo_erro", "atualizado_em"])
        return Resultado(dados={"status": "divergent"})
    novo = _status_cobranca(resposta_mp.get("status"))
    if cobranca.status == "paga" and novo != "estornada":
        # Webhook repetido de ciclo pago antes do espelho do
        # KPI: reconcilia sem baixar de novo.
        _registrar_pagamento_kpi(
            cobranca,
            email=(cobranca.assinatura.email_pagador
                   if cobranca.assinatura_id else ""))
        return Resultado(dados={"status": "updated"})
    if novo == cobranca.status:
        _registrar_pagamento_kpi(
            cobranca,
            email=(cobranca.assinatura.email_pagador
                   if cobranca.assinatura_id else ""))
        return Resultado(dados={"status": "updated"})
    cobranca.status = novo
    cobranca.tentativas += 1
    if novo == "paga":
        cobranca.pago_em = timezone.now()
    cobranca.save(using=_alias(), update_fields=[
        "status", "tentativas", "pago_em", "atualizado_em"])
    _registrar_pagamento_kpi(
        cobranca,
        email=(cobranca.assinatura.email_pagador
               if cobranca.assinatura_id else ""))
    if novo == "paga" and cobranca.assinatura_id:
        # Ciclo cobrado pelo botao que baixou depois, pelo
        # webhook: proxima cobranca avanca uma vez.
        assinatura = cobranca.assinatura
        if assinatura.proxima_cobranca and \
                assinatura.proxima_cobranca <= cobranca.vencimento:
            assinatura.status = "ativa"
            assinatura.proxima_cobranca = _proximo_vencimento(
                assinatura.dia_vencimento,
                hoje=cobranca.vencimento, incluir_hoje=False)
            assinatura.save(using=_alias(), update_fields=[
                "status", "proxima_cobranca", "atualizado_em"])
    if novo == "paga" and cobranca.metodo == "boleto_hibrido":
        gemeo = (cobranca.provedor_id_secundario
                 if str(payment_id) == cobranca.provedor_id
                 else cobranca.provedor_id)
        if gemeo:
            try:
                gateway_mod.cliente_mercadopago(
                    cobranca.academia_id,
                    transporte=transporte).cancelar_pagamento(gemeo)
            except Exception:
                logger.exception(
                    "Falha ao cancelar gemeo do boleto hibrido")
    return Resultado(dados={"status": "updated"})


def sincronizar_assinaturas(academia_id, transporte=None):
    """Espelha estado/falhas do provedor; avisa inadimplência."""
    AssinaturaAluno, CobrancaAluno = _modelos()
    mudancas = 0
    try:
        assinaturas = list(
            AssinaturaAluno.objects.using(_alias())
            .filter(academia_id=academia_id)
            .exclude(status="cancelada"))
    except DatabaseError:
        raise ErroDominio(MSG_0020, status=503)
    for assinatura in assinaturas:
        if not assinatura.provedor_id:
            continue
        try:
            if assinatura.metodo == "cartao_recorrente":
                cliente = gateway_mod.cliente_mercadopago(
                    academia_id, transporte=transporte)
                dados = cliente.consultar_assinatura(
                    assinatura.provedor_id)
                status_mp = str(dados.get("status") or "").lower()
                novo = {"authorized": "ativa", "paused": "pausada",
                        "cancelled": "cancelada",
                        "canceled": "cancelada"}.get(
                            status_mp, assinatura.status)
                for cob in cliente.cobrancas_da_assinatura(
                        assinatura.provedor_id):
                    if _espelhar_ciclo(
                            assinatura, cob,
                            transporte=transporte):
                        mudancas += 1
            else:
                cliente, _chave = gateway_mod.cliente_pix_automatico(
                    academia_id, transporte=transporte)
                dados = cliente.consultar_recorrencia(
                    assinatura.provedor_id)
                status_psp = str(dados.get("status") or "").upper()
                novo = {"APROVADA": "ativa", "CANCELADA": "cancelada",
                        "REJEITADA": "pausada",
                        "EXPIRADA": "pausada"}.get(
                            status_psp, assinatura.status)
        except ErroDominio:
            continue
        # Ciclo recusado espelhado marca inadimplente mesmo com
        # a assinatura authorized no provedor: nao sobrescrever.
        if assinatura.status == "inadimplente" and \
                novo == "ativa":
            novo = "inadimplente"
        if novo != assinatura.status:
            assinatura.status = novo
            assinatura.save(using=_alias(), update_fields=[
                "status", "atualizado_em"])
            mudancas += 1
    return mudancas


def _avancar_proxima_cobranca(assinatura, data_ciclo):
    """Proxima cobranca apos o ciclo concluido, uma vez so.

    Ancora no dia real do ciclo no provedor: se o admin mudou
    o dia do aluno depois da autorizacao, o Mercado Pago
    continua cobrando no dia contratado, e a tela nao pode
    mostrar outro. Mes curto nao muda a ancora (dia 31 em
    fevereiro vence dia 28 e volta a 31).
    """
    import calendar
    proxima = assinatura.proxima_cobranca
    if proxima is None or proxima > data_ciclo:
        return False
    ultimo = calendar.monthrange(
        data_ciclo.year, data_ciclo.month)[1]
    if data_ciclo.day != assinatura.dia_vencimento and \
            data_ciclo.day < ultimo:
        assinatura.dia_vencimento = data_ciclo.day
    assinatura.proxima_cobranca = _proximo_vencimento(
        assinatura.dia_vencimento, hoje=data_ciclo,
        incluir_hoje=False)
    return True


def _espelhar_ciclo(assinatura, cob, transporte=None):
    """Authorized payment do MP vira CobrancaAluno idempotente.

    Ciclo concluido (pago/recusado/cancelado) avanca a proxima
    cobranca da assinatura uma unica vez: repetir a
    sincronizacao nao avanca de novo, nao reconta a falha e
    nao muda o vencimento ja espelhado. Se o disparo do admin
    ja cobrou o mesmo ciclo pelo cartao salvo e o provedor
    debitar o ciclo agendado depois, o duplicado e estornado
    aqui e nunca avanca a proxima de novo.
    """
    _, CobrancaAluno = _modelos()
    payment_id = str(cob.get("payment_id") or cob.get("id") or "")
    if not payment_id:
        return False
    status_cob = str(cob.get("status") or "").lower()
    pagamento = cob.get("payment") or {}
    status_pag = str(pagamento.get("status") or "").lower()
    if status_cob == "processed" and status_pag == "approved":
        status = "paga"
    elif status_cob in ("recycling", "scheduled"):
        status = "pendente"
    elif status_cob in ("cancelled", "canceled"):
        status = "cancelada"
    elif status_cob == "processed" and status_pag in (
            "rejected", "cancelled", "canceled"):
        status = "recusada"
    else:
        # Processado ainda pendente/desconhecido no provedor:
        # nao vira recusada nem avanca a proxima cobranca.
        status = "pendente"
    # Agendado nasce sem payment_id (referencia pelo id do
    # authorized payment) e processado ganha payment_id: os
    # dois ids sao o mesmo ciclo, nunca duas cobrancas.
    referencias = [
        f"erpway-ciclo-{assinatura.pk}-{ident}"
        for ident in dict.fromkeys(
            [payment_id, str(cob.get("id") or "")]) if ident]
    existente = (CobrancaAluno.objects.using(_alias())
                 .filter(referencia_externa__in=referencias)
                 .first())
    referencia = (existente.referencia_externa if existente
                  else referencias[0])
    debito = str(cob.get("debit_date")
                 or cob.get("date_created") or "")[:10]
    try:
        from datetime import date as _date
        data_debito = _date.fromisoformat(debito)
    except ValueError:
        data_debito = None
    data_ciclo = (existente.vencimento if existente
                  else data_debito
                  or assinatura.proxima_cobranca) \
        or timezone.localdate()
    duplicada = status == "paga" and CobrancaAluno.objects \
        .using(_alias()).filter(
            assinatura=assinatura,
            metodo="cartao_recorrente",
            vencimento=data_ciclo, status="paga",
            referencia_externa__startswith=(
                "erpway-ciclo-manual-")).exists()
    if duplicada:
        try:
            cliente = gateway_mod.cliente_mercadopago(
                assinatura.academia_id, transporte=transporte)
            cliente.estornar_pagamento(
                payment_id,
                f"erpway-estorno-duplicado-{assinatura.pk}-"
                f"{payment_id}")
            status = "estornada"
        except Exception:
            # Sem estorno confirmado nao finge: fica paga e a
            # proxima sincronizacao tenta estornar de novo.
            logger.exception(
                "Falha ao estornar ciclo duplicado da "
                "assinatura %s", assinatura.pk)
    cobranca, criada = CobrancaAluno.objects.using(
        _alias()).update_or_create(
        referencia_externa=referencia,
        defaults={
            "academia_id": assinatura.academia_id,
            "assinatura": assinatura,
            "cod_aluno": assinatura.cod_aluno,
            "metodo": assinatura.metodo,
            "competencia": (existente.competencia if existente
                            else data_ciclo.strftime("%Y%m")),
            "valor": assinatura.valor,
            "vencimento": data_ciclo,
            "status": status, "provedor_id": payment_id,
            "pago_em": (None if status == "estornada" else
                        existente.pago_em if existente
                        and existente.pago_em else
                        timezone.now() if status == "paga"
                        else None),
        })
    mudou = criada or (existente is not None
                       and existente.status != status)
    campos = []
    if status == "recusada" and mudou:
        assinatura.status = "inadimplente"
        assinatura.tentativas_falha += 1
        assinatura.ultima_falha = "cobrança recusada pelo provedor"
        campos += ["status", "tentativas_falha", "ultima_falha"]
    if not duplicada and status in (
            "paga", "recusada", "cancelada") and \
            _avancar_proxima_cobranca(assinatura, data_ciclo):
        campos += ["dia_vencimento", "proxima_cobranca"]
        mudou = True
    if campos:
        assinatura.save(using=_alias(), update_fields=list(
            dict.fromkeys(campos + ["atualizado_em"])))
    if cob.get("payment_id") and status_cob not in (
            "scheduled", "recycling"):
        # So pagamento real entra no KPI: ciclo agendado tem
        # id de authorized payment, nao de pagamento. Espelha
        # mesmo sem mudanca: ciclo pago antes do espelho do
        # KPI reconcilia na sincronizacao, sem somar de novo.
        _registrar_pagamento_kpi(
            cobranca, email=assinatura.email_pagador)
    return mudou


def gerar_cobrancas_pix_automatico(academia_id, transporte=None,
                                   hoje=None):
    """Envia a cobrança do ciclo (2-10 dias antes do vencimento)."""
    AssinaturaAluno, CobrancaAluno = _modelos()
    hoje = hoje or timezone.localdate()
    enviadas = 0
    assinaturas = list(
        AssinaturaAluno.objects.using(_alias())
        .filter(academia_id=academia_id, metodo="pix_automatico",
                status="ativa",
                proxima_cobranca__lte=hoje + timedelta(days=10),
                proxima_cobranca__gte=hoje))
    if not assinaturas:
        return 0
    cliente, chave = gateway_mod.cliente_pix_automatico(
        academia_id, transporte=transporte)
    for assinatura in assinaturas:
        aluno = _dados_aluno(assinatura.cod_aluno)
        txid = uuid.uuid4().hex[:35]
        resposta = cliente.criar_cobranca(
            txid=txid, id_rec=assinatura.provedor_id,
            valor=assinatura.valor,
            data_vencimento=assinatura.proxima_cobranca.isoformat(),
            chave_pix=chave, devedor_cpf=aluno["documento"],
            devedor_nome=aluno["nome"])
        CobrancaAluno.objects.using(_alias()).create(
            academia_id=academia_id, assinatura=assinatura,
            cod_aluno=assinatura.cod_aluno, metodo="pix_automatico",
            competencia=assinatura.proxima_cobranca.strftime("%Y%m"),
            valor=assinatura.valor,
            vencimento=assinatura.proxima_cobranca,
            status="pendente", provedor_id=txid,
            referencia_externa=f"erpway-pixauto-cobr-{txid}")
        assinatura.proxima_cobranca = _proximo_vencimento(
            assinatura.dia_vencimento,
            hoje=assinatura.proxima_cobranca, incluir_hoje=False)
        assinatura.save(using=_alias(), update_fields=[
            "proxima_cobranca", "atualizado_em"])
        enviadas += 1
    return enviadas


def assinaturas_automaticas(academia_id):
    """Recorrencias vivas para o admin acompanhar no Financeiro."""
    AssinaturaAluno, _ = _modelos()
    try:
        return list(
            AssinaturaAluno.objects.using(_alias())
            .filter(academia_id=academia_id)
            .exclude(status="cancelada")
            .order_by("proxima_cobranca", "cod_aluno")[:100])
    except DatabaseError:
        return []


def _cartao_salvo_do_pagador(cliente, assinatura, dados_assinatura):
    """(customer_id, card_id, bandeira) do cartao autorizado.

    A assinatura guarda card_id/payer_id no provedor. Ordem:
    match exato do card_id na lista do cliente achado pelo
    e-mail do pagador; cliente do e-mail + card_id autorizado
    na assinatura (cartao de assinatura nem sempre aparece na
    lista do cliente); payer_id da assinatura + card_id. Sem
    localizar o mesmo cartao autorizado, nao cobra: cobrar
    outro cartao do cliente seria cobrar sem autorizacao.
    """
    card_id = str(dados_assinatura.get("card_id") or "")
    payer_id = str(dados_assinatura.get("payer_id") or "")
    bandeira = str(dados_assinatura.get("payment_method_id")
                   or assinatura.cartao_bandeira or "")
    email = (assinatura.email_pagador or "").strip().lower()
    clientes_email = []
    if email:
        for customer in cliente.buscar_clientes(email):
            customer_id = str(customer.get("id") or "")
            if not customer_id:
                continue
            clientes_email.append(customer_id)
            cartoes = customer.get("cards")
            if not isinstance(cartoes, list) or not cartoes:
                cartoes = cliente.cartoes_do_cliente(customer_id)
            for cartao in cartoes:
                if not isinstance(cartao, dict):
                    continue
                mesmo = card_id and \
                    str(cartao.get("id") or "") == card_id
                final = str(
                    cartao.get("last_four_digits") or "")[-4:]
                if mesmo or (not card_id
                             and assinatura.cartao_final
                             and final == assinatura.cartao_final):
                    return (customer_id,
                            str(cartao.get("id") or ""),
                            bandeira or str(
                                (cartao.get("payment_method")
                                 or {}).get("id") or ""))
    if card_id and clientes_email:
        return clientes_email[0], card_id, bandeira
    if card_id and payer_id:
        return payer_id, card_id, bandeira
    raise ErroDominio(
        "Cartão: não foi possível localizar o cartão salvo do "
        "aluno no Mercado Pago para cobrar agora. A cobrança "
        "agendada do provedor segue valendo; nada foi cobrado "
        "por este disparo.")


def cobrar_ciclos_cartao_vencidos(academia_id, transporte=None,
                                  hoje=None):
    """Cobra na hora o ciclo de cartao ja vencido, sem duplicar.

    Assinaturas do Mercado Pago nao gera a cobranca na hora do
    clique: ela nasce na data agendada, as vezes horas depois,
    e o botao so sincronizava (Jonathan, 2026-12-30: disparou
    e nao foi cobranca nenhuma). Aqui o ciclo vencido e
    cobrado pelo cartao salvo autorizado,
    com a assinatura pausada durante a cobranca para o
    provedor nao gerar o mesmo ciclo em paralelo, e reativada
    em seguida para os proximos meses. Ciclo ja pago ou com
    cobranca manual em processamento nunca e cobrado de novo.
    Ciclo apenas agendado no provedor (pendente espelhada) nao
    bloqueia: era ele que fazia o disparo voltar zero sem
    erro (Jonathan, 2026-12-30, segundo disparo). Cobrado na
    hora, o agendado sai do historico como cancelado e, se o
    provedor debitar mesmo assim, _espelhar_ciclo estorna o
    duplicado. Pular ciclo sempre volta aviso nomeado, nunca
    zero silencioso.
    """
    AssinaturaAluno, CobrancaAluno = _modelos()
    hoje = hoje or timezone.localdate()
    resultado = {"cobradas": 0, "recusadas": 0, "erros": [],
                 "avisos": []}
    try:
        assinaturas = list(
            AssinaturaAluno.objects.using(_alias())
            .filter(academia_id=academia_id,
                    metodo="cartao_recorrente",
                    status__in=["ativa", "inadimplente",
                                "pausada"],
                    proxima_cobranca__isnull=False,
                    proxima_cobranca__lte=hoje)
            .exclude(provedor_id=""))
    except DatabaseError:
        raise ErroDominio(MSG_0020, status=503)
    if not assinaturas:
        # Sem ciclo vencido nao e zero silencioso: avisa a
        # proxima data para o admin saber que nao ha o que
        # cobrar agora.
        proxima = (AssinaturaAluno.objects.using(_alias())
                   .filter(academia_id=academia_id,
                           metodo="cartao_recorrente",
                           status__in=["ativa", "inadimplente",
                                       "pausada"],
                           proxima_cobranca__gt=hoje)
                   .order_by("proxima_cobranca")
                   .values_list("proxima_cobranca", flat=True)
                   .first())
        if proxima:
            resultado["avisos"].append(
                "Cartão: nenhum ciclo vencido; próxima "
                f"cobrança em {proxima:%d/%m/%Y}.")
        return resultado
    cliente = gateway_mod.cliente_mercadopago(
        academia_id, transporte=transporte)
    for assinatura in assinaturas:
        vencimento = assinatura.proxima_cobranca
        existentes = list(
            CobrancaAluno.objects.using(_alias()).filter(
                assinatura=assinatura,
                metodo="cartao_recorrente",
                vencimento=vencimento,
                status__in=["paga", "pendente"]))
        bloqueia = any(
            c.status == "paga" or c.referencia_externa
            .startswith("erpway-ciclo-manual-")
            for c in existentes)
        if bloqueia:
            resultado["avisos"].append(
                "Cartão: ciclo de "
                f"{vencimento:%d/%m/%Y} já pago ou em "
                "processamento; nada foi cobrado de novo.")
            continue
        agendadas = [c for c in existentes
                     if c.status == "pendente"]
        tentativas = CobrancaAluno.objects.using(_alias()).filter(
            assinatura=assinatura, metodo="cartao_recorrente",
            vencimento=vencimento, status="recusada").count()
        referencia = (f"erpway-ciclo-manual-{assinatura.pk}-"
                      f"{vencimento:%Y%m%d}-{tentativas + 1}")
        reativar = False
        try:
            dados = cliente.consultar_assinatura(
                assinatura.provedor_id)
            status_mp = str(dados.get("status") or "").lower()
            if status_mp in ("cancelled", "canceled"):
                raise ErroDominio(
                    "Cartão: assinatura cancelada no provedor; "
                    "nada foi cobrado.")
            customer_id, card_id, bandeira = \
                _cartao_salvo_do_pagador(
                    cliente, assinatura, dados)
            # Assinatura pausada no provedor (a pausa do
            # disparo anterior espelhada pela sincronizacao)
            # entra e e reativada depois de cobrar: era ela
            # que fazia o ciclo vencido sumir sem erro.
            reativar = status_mp in ("authorized", "paused")
            if status_mp == "authorized":
                cliente.pausar_assinatura(
                    assinatura.provedor_id, pausar=True)
            try:
                token_resp = cliente.token_cartao_salvo(
                    card_id, customer_id)
                token = str(token_resp.get("id") or "")
                issuer_id = token_resp.get("issuer_id") or (
                    token_resp.get("issuer") or {}).get("id")
                if not token:
                    raise ErroDominio(
                        "Cartão: o provedor não gerou o código "
                        "do cartão salvo. Nada foi cobrado.")
                resposta = cliente.cobrar_cartao_salvo(
                    valor=assinatura.valor, token=token,
                    payment_method_id=bandeira,
                    customer_id=customer_id,
                    email=assinatura.email_pagador,
                    referencia=referencia,
                    descricao="Mensalidade academia",
                    assinatura_id=assinatura.provedor_id,
                    vencimento_iso=vencimento.isoformat(),
                    issuer_id=issuer_id,
                    notification_url=metodos_mod.url_notificacao())
            finally:
                if reativar:
                    try:
                        cliente.pausar_assinatura(
                            assinatura.provedor_id, pausar=False)
                    except Exception:
                        logger.exception(
                            "Falha ao reativar assinatura %s",
                            assinatura.pk)
                        resultado["erros"].append(
                            "Cartão: cobrança feita, mas a "
                            "assinatura ficou pausada no "
                            "provedor; reative no Mercado Pago "
                            "para os próximos meses.")
        except ErroDominio as erro:
            resultado["erros"].append(erro.mensagem)
            continue
        except Exception:
            logger.exception(
                "Falha ao cobrar ciclo vencido da assinatura %s",
                assinatura.pk)
            resultado["erros"].append(
                "Cartão: falha ao cobrar o ciclo vencido. "
                "Tente de novo.")
            continue
        status_pag = str(resposta.get("status") or "").lower()
        status = ("paga" if status_pag == "approved" else
                  "pendente" if status_pag in (
                      "pending", "in_process", "authorized")
                  else "recusada")
        cobranca, _criada = CobrancaAluno.objects.using(
            _alias()).update_or_create(
            referencia_externa=referencia,
            defaults={
                "academia_id": academia_id,
                "assinatura": assinatura,
                "cod_aluno": assinatura.cod_aluno,
                "metodo": "cartao_recorrente",
                "competencia": vencimento.strftime("%Y%m"),
                "valor": assinatura.valor,
                "vencimento": vencimento,
                "status": status,
                "provedor_id": str(resposta.get("id") or "")
                or None,
                "pago_em": timezone.now()
                if status == "paga" else None,
                "ultimo_erro": "" if status != "recusada" else
                str(resposta.get("status_detail") or "")[:300],
            })
        _registrar_pagamento_kpi(
            cobranca, email=assinatura.email_pagador)
        if status in ("paga", "pendente"):
            for agendada in agendadas:
                agendada.status = "cancelada"
                agendada.ultimo_erro = (
                    "Ciclo cobrado pelo disparo do admin; "
                    "se o provedor debitar o agendado, o "
                    "duplicado é estornado.")
                agendada.save(using=_alias(), update_fields=[
                    "status", "ultimo_erro", "atualizado_em"])
        campos = ["status", "atualizado_em"]
        if status == "paga":
            assinatura.status = "ativa"
            assinatura.ultima_falha = ""
            assinatura.proxima_cobranca = _proximo_vencimento(
                assinatura.dia_vencimento, hoje=vencimento,
                incluir_hoje=False)
            campos += ["ultima_falha", "proxima_cobranca"]
            resultado["cobradas"] += 1
        elif status == "recusada":
            assinatura.status = "inadimplente"
            assinatura.tentativas_falha += 1
            assinatura.ultima_falha = \
                "cobrança recusada pelo provedor"
            campos += ["tentativas_falha", "ultima_falha"]
            resultado["recusadas"] += 1
        else:
            assinatura.status = "ativa"
            resultado["cobradas"] += 1
        assinatura.save(using=_alias(), update_fields=campos)
    return resultado


def disparar_cobrancas_automaticas(academia_id, transporte=None,
                                   hoje=None):
    """Botao do admin: roda o ciclo automatico agora.

    Pix Automatico: envia a cobranca do ciclo que vence na
    janela do PSP. Cartao recorrente: sincroniza os ciclos do
    provedor e cobra na hora, pelo cartao salvo, o ciclo ja
    vencido que o provedor ainda nao gerou. Uma frente
    falhando nao derruba a outra, e o erro volta nomeado, sem
    fingir cobranca feita.
    """
    resultado = {"pix_enviadas": 0, "assinaturas_atualizadas": 0,
                 "cartao_cobradas": 0, "cartao_recusadas": 0,
                 "erros": [], "avisos": []}
    try:
        resultado["pix_enviadas"] = \
            gerar_cobrancas_pix_automatico(
                academia_id, transporte=transporte, hoje=hoje)
    except ErroDominio as erro:
        resultado["erros"].append(
            f"Pix Automático: {erro.mensagem}")
    except Exception:
        logger.exception(
            "Falha ao disparar Pix Automatico da academia %s",
            academia_id)
        resultado["erros"].append(
            "Pix Automático: falha ao enviar a cobrança do "
            "ciclo. Tente de novo.")
    try:
        resultado["assinaturas_atualizadas"] = \
            sincronizar_assinaturas(
                academia_id, transporte=transporte)
    except ErroDominio as erro:
        resultado["erros"].append(f"Cartão: {erro.mensagem}")
    except Exception:
        logger.exception(
            "Falha ao sincronizar assinaturas da academia %s",
            academia_id)
        resultado["erros"].append(
            "Cartão: falha ao sincronizar com o provedor. "
            "Tente de novo.")
    try:
        cartao = cobrar_ciclos_cartao_vencidos(
            academia_id, transporte=transporte, hoje=hoje)
        resultado["cartao_cobradas"] = cartao["cobradas"]
        resultado["cartao_recusadas"] = cartao["recusadas"]
        resultado["erros"].extend(cartao["erros"])
        resultado["avisos"].extend(cartao.get("avisos", []))
    except ErroDominio as erro:
        resultado["erros"].append(erro.mensagem)
    except Exception:
        logger.exception(
            "Falha ao cobrar ciclos vencidos da academia %s",
            academia_id)
        resultado["erros"].append(
            "Cartão: falha ao cobrar o ciclo vencido. "
            "Tente de novo.")
    # Ciclo pago antes do espelho do KPI entra no Faturamento
    # aprovado neste disparo, sem cobrar nem somar de novo.
    reconciliar_kpi_cobrancas(academia_id)
    return resultado


def cobrar_via_gateway(contexto, cod_aluno, dados, transporte=None):
    """Checkout multi-gateway/banco direto numa tela so.

    Mercado Pago segue no fluxo proprio ja provado; os demais
    gateways cobram pela conta da academia via adaptador e o
    banco direto gera BR Code Pix na chave dela, com baixa pela
    conferencia manual (baixa_manual) ou webhook do PSP.
    """
    from . import adaptadores
    contexto.exigir_escrita()
    academia_id = contexto.academia_id
    metodo = str(dados.get("metodo") or "")
    gateway_mod.exigir_metodo(academia_id, metodo)
    aluno = _dados_aluno(cod_aluno)
    aluno = {**aluno, "cod_aluno": cod_aluno,
             "nome_completo": aluno["nome"]}
    referencia = _referencia("gateway", academia_id, cod_aluno)
    vencimento = _proximo_vencimento(_dia_do_aluno(contexto, aluno))
    if metodo in ("pix_manual", "cartao_parcelado"):
        vencimento = timezone.localdate()
    gateway = gateway_mod.gateway_da_academia(academia_id)
    config = gateway_mod._config(academia_id)
    if metodo == "pix_automatico":
        # Pix Automatico roda no PSP da academia, qualquer que
        # seja o gateway escolhido para os demais metodos.
        return autorizar_pix_automatico(
            contexto, cod_aluno, dados, transporte=transporte)
    if gateway == "banco_direto":
        if metodo != "pix_manual":
            raise ErroDominio(
                "Banco direto cobra Pix pela chave da academia; "
                "boleto/recorrência usam a API do banco/PSP "
                "conectada em Financeiro.", status=403)
        from ...models_plataforma import Academia
        academia = Academia.objects.using(_alias()).filter(
            pk=academia_id).first()
        # txid curto e unico: referencia longa truncada perderia
        # a parte aleatoria e repetiria entre geracoes.
        txid = "WG" + uuid.uuid4().hex[:23].upper()
        qr = adaptadores.br_code_pix(
            config.chave_pix,
            config.nome_recebedor or (academia.nome if academia else ""),
            config.cidade_recebedor,
            aluno["valor"], txid)
        qr_base64 = adaptadores.qr_png_base64(qr)
        cobranca = _registrar_cobranca(
            contexto, cod_aluno, metodo, aluno["valor"],
            vencimento, referencia, {"id": txid},
            qr_code=qr, qr_base64=qr_base64)
        return Resultado(dados={
            "cobranca_id": cobranca.pk, "qr_code": qr,
            "qr_code_base64": qr_base64, "valor": aluno["valor"],
            "expira_em": expira_em_cobranca(cobranca).isoformat(),
            "status": "pending", "gateway": gateway},
            mensagem="Pix gerado direto na chave da academia. "
                     "A baixa acontece na conferência da academia.")
    token, _segredo, _origem = gateway_mod.credenciais(academia_id)
    cliente = adaptadores.cliente_para(config, token,
                                       transporte=transporte)
    if cliente is None:
        raise ErroDominio(
            "Este gateway usa o fluxo próprio dele na tela.",
            status=403)
    endereco = {campo: str(dados.get(campo) or "") for campo in
                ("cep", "rua", "numero", "bairro", "cidade", "uf")}
    base_url = (getattr(settings, "ERP_BASE_URL", "") or "").rstrip("/")
    resultado = cliente.cobrar(metodo, aluno, aluno["valor"],
                               referencia, {
        "vencimento": vencimento.isoformat(),
        "parcelas": dados.get("parcelas"),
        "endereco": {
            "street": endereco["rua"], "number": endereco["numero"],
            "locality": endereco["bairro"], "city": endereco["cidade"],
            "region_code": endereco["uf"].upper(),
            "postal_code": re.sub(r"\D", "", endereco["cep"]),
            "country": "BR"},
        "notification_url": (
            f"{base_url}/webhook/{gateway}/" if base_url else ""),
    })
    cobranca = _registrar_cobranca(
        contexto, cod_aluno, metodo, aluno["valor"], vencimento,
        referencia, {"id": resultado.get("provedor_id", "")},
        parcelas=int(dados.get("parcelas") or 1),
        secundario=resultado.get("provedor_id_secundario", ""),
        boleto_url=resultado.get("boleto_url", ""),
        codigo_barras=resultado.get("linha_digitavel", ""),
        qr_code=resultado.get("qr_code", ""),
        qr_base64=resultado.get("qr_code_base64", ""))
    if metodo == "cartao_recorrente":
        # Recorrente fora do Mercado Pago tambem vira
        # assinatura do aluno: cancelar, proxima cobranca e
        # ciclos do webhook penduram nela. O id do provedor
        # (assinatura Asaas, link Pagar.me, sessao Stripe) e
        # trocado pelo id da assinatura quando o webhook de
        # criacao chega.
        AssinaturaAluno, _ = _modelos()
        try:
            AssinaturaAluno.objects.using(_alias()).create(
                academia_id=academia_id, cod_aluno=cod_aluno,
                metodo="cartao_recorrente",
                status="pendente_autorizacao",
                valor=aluno["valor"],
                dia_vencimento=vencimento.day,
                provedor_id=(resultado.get("assinatura_id")
                             or resultado.get("provedor_id", "")),
                referencia_externa=referencia,
                email_pagador=aluno["email"],
                proxima_cobranca=vencimento)
        except DatabaseError:
            logger.exception(
                "Assinatura do gateway nao registrada %s",
                referencia)
    return Resultado(dados={
        "cobranca_id": cobranca.pk, "gateway": gateway,
        "url": resultado.get("url", ""),
        "qr_code": resultado.get("qr_code", ""),
        "qr_code_base64": resultado.get("qr_code_base64", ""),
        "boleto_url": resultado.get("boleto_url", ""),
        "expira_em": (expira_em_cobranca(cobranca).isoformat()
                      if expira_em_cobranca(cobranca) else None)},
        mensagem="Cobrança criada na conta da academia.")


def _webhook_autorizado(gateway, cabecalhos, corpo_bruto,
                        token_academia, segredo):
    """Assinatura de cada provedor, nunca segredo global.

    Asaas: header asaas-access-token igual ao authToken do
    webhook. Pagar.me: Basic Auth configurado no webhook (senha
    = segredo guardado). PagBank: x-authenticity-token =
    SHA-256(token da conta + "-" + corpo bruto). Stripe:
    Stripe-Signature HMAC-SHA256 de "t.corpo" com o whsec da
    academia, tolerancia de 5 minutos. Banco direto/PSP:
    x-webhook-secret igual ao segredo guardado.
    """
    import base64 as b64_mod
    import hashlib
    import hmac as hmac_mod
    import time as time_mod
    if gateway == "asaas":
        enviado = str(cabecalhos.get("asaas-access-token") or "")
        return bool(segredo) and hmac_mod.compare_digest(
            segredo, enviado)
    if gateway == "pagarme":
        auth = str(cabecalhos.get("authorization") or "")
        if auth.startswith("Basic "):
            try:
                decodificado = b64_mod.b64decode(
                    auth[6:]).decode("utf-8", "ignore")
            except Exception:
                decodificado = ""
            senha = decodificado.partition(":")[2]
            return bool(segredo) and hmac_mod.compare_digest(
                segredo, senha)
        enviado = str(cabecalhos.get("x-webhook-secret") or "")
        return bool(segredo) and hmac_mod.compare_digest(
            segredo, enviado)
    if gateway == "pagbank":
        enviado = str(
            cabecalhos.get("x-authenticity-token") or "")
        if enviado and token_academia:
            # Contrato PagBank: token + "-" + corpo bruto
            # exato; sem o hifen nenhuma baixa real valida.
            esperado = hashlib.sha256(
                token_academia.encode() + b"-"
                + (corpo_bruto or b"")).hexdigest()
            if hmac_mod.compare_digest(esperado, enviado):
                return True
        enviado = str(cabecalhos.get("x-webhook-secret") or "")
        return bool(segredo) and hmac_mod.compare_digest(
            segredo, enviado)
    if gateway == "stripe":
        assinatura = str(cabecalhos.get("stripe-signature") or "")
        partes = dict(
            item.split("=", 1) for item in assinatura.split(",")
            if "=" in item)
        carimbo = partes.get("t", "")
        v1 = partes.get("v1", "")
        if not segredo or not carimbo or not v1:
            return False
        try:
            if abs(time_mod.time() - int(carimbo)) > 300:
                return False
        except ValueError:
            return False
        esperado = hmac_mod.new(
            segredo.encode(),
            carimbo.encode() + b"." + (corpo_bruto or b""),
            hashlib.sha256).hexdigest()
        return hmac_mod.compare_digest(esperado, v1)
    enviado = str(cabecalhos.get("x-webhook-secret") or "")
    return bool(segredo) and hmac_mod.compare_digest(
        segredo, enviado)


def _baixar_ciclo_gateway(cobranca, provedor_ciclo_id):
    """Baixa a cobranca ou cria o ciclo pago seguinte.

    Recorrente fora do Mercado Pago: o primeiro ciclo baixa a
    cobranca registrada; ciclo novo do provedor (id diferente,
    cobranca ja paga) nasce como cobranca paga propria, uma
    vez so pelo id do provedor. Repetir o webhook nao duplica.
    """
    _, CobrancaAluno = _modelos()
    if provedor_ciclo_id:
        existente = CobrancaAluno.objects.using(_alias()).filter(
            provedor_id=provedor_ciclo_id).first()
        if existente is not None:
            if existente.status != "paga":
                existente.status = "paga"
                existente.pago_em = timezone.now()
                existente.save(using=_alias(), update_fields=[
                    "status", "pago_em", "atualizado_em"])
            return existente
    if cobranca.status != "paga":
        cobranca.status = "paga"
        cobranca.pago_em = timezone.now()
        cobranca.tentativas += 1
        campos = ["status", "pago_em", "tentativas",
                  "atualizado_em"]
        if provedor_ciclo_id and not cobranca.provedor_id:
            cobranca.provedor_id = provedor_ciclo_id
            campos.append("provedor_id")
        cobranca.save(using=_alias(), update_fields=campos)
        return cobranca
    if not provedor_ciclo_id:
        return cobranca
    referencia = (
        f"{cobranca.referencia_externa}-ciclo-"
        f"{provedor_ciclo_id}")[:100]
    ciclo, _criado = CobrancaAluno.objects.using(
        _alias()).get_or_create(
        referencia_externa=referencia,
        defaults={
            "academia_id": cobranca.academia_id,
            "assinatura_id": cobranca.assinatura_id,
            "cod_aluno": cobranca.cod_aluno,
            "metodo": cobranca.metodo,
            "competencia": pix_mod.competencia_atual(),
            "valor": cobranca.valor,
            "vencimento": timezone.localdate(),
            "status": "paga",
            "provedor_id": provedor_ciclo_id,
            "pago_em": timezone.now()})
    return ciclo


def processar_webhook_gateway(gateway, corpo, cabecalhos,
                              corpo_bruto=b""):
    """Baixa idempotente dos gateways/banco direto.

    So baixa com a assinatura do provedor conferida contra a
    credencial da propria academia (nunca a global), gateway da
    rota igual ao configurado na academia e valor igual ao da
    cobranca. Formato de cada provedor lido no campo dele:
    Asaas payment.externalReference/value em reais (ciclo da
    assinatura tambem pelo payment.subscription); PagBank
    reference_id + charges[].status/amount.value em centavos;
    Pagar.me data.code/order.code/customer.code + amount em
    centavos, invoice.paid/charge.paid nos ciclos e
    subscription.created ligando o id da assinatura; Stripe
    sessao (client_reference_id/amount_total/payment_status) e
    invoice.paid dos ciclos (referencia em
    parent.subscription_details.metadata, valor amount_paid).
    """
    _, CobrancaAluno = _modelos()
    referencia = ""
    valor = None
    pago = False
    provedor_ciclo_id = ""
    assinatura_id_nova = ""
    busca_secundario = ""
    if isinstance(corpo, dict):
        if gateway == "asaas":
            pagamento = corpo.get("payment") or {}
            referencia = str(
                pagamento.get("externalReference") or "")
            busca_secundario = str(
                pagamento.get("subscription") or "")
            provedor_ciclo_id = str(pagamento.get("id") or "")
            valor = pagamento.get("value")
            pago = str(corpo.get("event") or "").upper() in {
                "PAYMENT_CONFIRMED", "PAYMENT_RECEIVED"} and \
                str(pagamento.get("status") or "").upper() in {
                    "CONFIRMED", "RECEIVED", ""}
        elif gateway == "pagbank":
            referencia = str(corpo.get("reference_id") or "")
            for cobranca_pg in corpo.get("charges") or []:
                if str(cobranca_pg.get("status") or "").upper() \
                        == "PAID":
                    pago = True
                    provedor_ciclo_id = str(
                        cobranca_pg.get("id") or "")
                    valor = (cobranca_pg.get("amount") or {}).get(
                        "value")
                    if valor is not None:
                        valor = Decimal(str(valor)) / 100
                    break
        elif gateway == "pagarme":
            dados = corpo.get("data") or {}
            referencia = str(
                dados.get("code")
                or (dados.get("order") or {}).get("code")
                or (dados.get("metadata") or {}).get("referencia")
                or (dados.get("customer") or {}).get("code")
                or "")
            tipo = str(corpo.get("type") or "").lower()
            if tipo == "subscription.created":
                assinatura_id_nova = str(dados.get("id") or "")
            pago = tipo in {
                "order.paid", "charge.paid", "invoice.paid"}
            provedor_ciclo_id = str(dados.get("id") or "") \
                if tipo in ("charge.paid", "invoice.paid") else ""
            bruto = dados.get("amount")
            if bruto is not None:
                valor = Decimal(str(bruto)) / 100
        elif gateway == "stripe":
            objeto = (corpo.get("data") or {}).get("object") or {}
            tipo = str(corpo.get("type") or "")
            if tipo == "invoice.paid":
                detalhes = (
                    (objeto.get("parent") or {})
                    .get("subscription_details") or {})
                referencia = str(
                    (detalhes.get("metadata") or {})
                    .get("referencia")
                    or (objeto.get("subscription_details") or {})
                    .get("metadata", {}).get("referencia")
                    or "")
                assinatura_id_nova = str(
                    detalhes.get("subscription")
                    or objeto.get("subscription") or "")
                provedor_ciclo_id = str(objeto.get("id") or "")
                pago = True
                bruto = objeto.get("amount_paid")
                if bruto is not None:
                    valor = Decimal(str(bruto)) / 100
            else:
                referencia = str(
                    objeto.get("client_reference_id")
                    or (objeto.get("metadata") or {})
                    .get("referencia") or "")
                assinatura_id_nova = str(
                    objeto.get("subscription") or "")
                pago = (
                    tipo == "checkout.session.completed"
                    and objeto.get("payment_status") == "paid") or \
                    tipo == \
                    "checkout.session.async_payment_succeeded"
                bruto = objeto.get("amount_total")
                if bruto is not None:
                    valor = Decimal(str(bruto)) / 100
        else:
            referencia = str(
                corpo.get("referencia")
                or corpo.get("externalReference") or "")
            valor = corpo.get("valor")
            pago = str(corpo.get("status") or "").upper() in {
                "PAGO", "PAID", "RECEIVED", "CONFIRMED"}
    if not referencia and not busca_secundario:
        return Resultado(dados={"status": "ignored"})
    try:
        cobranca = None
        if referencia:
            cobranca = CobrancaAluno.objects.using(
                _alias()).filter(
                referencia_externa=referencia).first()
        if cobranca is None and busca_secundario:
            cobranca = CobrancaAluno.objects.using(
                _alias()).filter(
                provedor_id_secundario=busca_secundario).first()
    except DatabaseError:
        return Resultado(dados={"status": "ignored"})
    if cobranca is None:
        return Resultado(dados={"status": "ignored"})
    config = gateway_mod._config(cobranca.academia_id)
    if config is None or config.gateway != gateway:
        raise ErroDominio("Webhook não autorizado.", status=403)
    token, segredo, origem = gateway_mod.credenciais(
        cobranca.academia_id)
    if origem != "academia":
        token = ""
    if gateway != "banco_direto" and not segredo \
            and gateway != "pagbank":
        raise ErroDominio("Webhook não autorizado.", status=403)
    if not _webhook_autorizado(
            gateway, cabecalhos, corpo_bruto, token, segredo):
        raise ErroDominio("Webhook não autorizado.", status=403)
    if valor is not None:
        if Decimal(str(valor)) != cobranca.valor:
            cobranca.ultimo_erro = "valor divergente no webhook"
            cobranca.save(using=_alias(), update_fields=[
                "ultimo_erro", "atualizado_em"])
            return Resultado(dados={"status": "divergent"})
    if assinatura_id_nova:
        AssinaturaAluno, _ = _modelos()
        consulta = AssinaturaAluno.objects.using(
            _alias()).filter(
            referencia_externa=cobranca.referencia_externa,
            academia_id=cobranca.academia_id)
        if not pago:
            consulta = consulta.exclude(
                status__in=("ativa", "cancelada"))
        consulta.update(
            provedor_id=assinatura_id_nova,
            status="ativa" if pago else "pendente_autorizacao",
            atualizado_em=timezone.now())
    if pago:
        baixada = _baixar_ciclo_gateway(
            cobranca, provedor_ciclo_id)
        logger.info(
            "Webhook %s baixou cobranca %s", gateway, baixada.pk)
    return Resultado(dados={"status": "updated"})
