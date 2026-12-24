"""Escritas ORM de pagamentos e intencao Pix (B06)."""

from .base import *  # noqa: F401,F403
from .base import _escrever, _carimbar, _decimal

def registrar_pagamento(registro, fallback_supabase):
    """Registra o Pix gerado, idempotente por ``mp_payment_id``.

    Se o registro ja existe (repeticao apos falha ambigua, webhook
    que chegou antes), devolve o existente sem sobrescrever status
    nem QR: valor velho nunca se passa pelo atual e aprovado nunca
    volta a pendente por esta via. ``data_pagamento`` nasce nula:
    pendente nao prova pagamento (o default ``now()`` do DDL e a
    divergencia conhecida); quem aprova carimba em
    :func:`atualizar_status_pagamento`.
    """
    registro = _carimbar(dict(registro))

    def escrita():
        agora = timezone.now()
        padroes = {
            "aluno_id": registro["aluno"],
            "email": registro["email"],
            "valor": _decimal(registro["valor"]),
            "status": registro.get("status") or "pending",
            "qr_code": registro.get("qr_code"),
            "qr_code_base64": registro.get("qr_code_base64"),
            "criado_em": agora,
            "atualizado_em": agora,
            "data_pagamento": None,
            "academia_id": registro.get("academia_id"),
        }
        try:
            pagamento, _criado = PagamentoEspelho.objects.using(
                ALIAS_ERP).get_or_create(
                    mp_payment_id=str(registro["mp_payment_id"]),
                    defaults=padroes)
        except IntegrityError:
            # Corrida entre duas gravacoes do mesmo Pix: a chave
            # unica ja decidiu; devolve o registro vencedor.
            pagamento = PagamentoEspelho.objects.using(ALIAS_ERP).get(
                mp_payment_id=str(registro["mp_payment_id"]))
        return pagamento.id

    return _escrever(
        "pagamento (registro do Pix)", escrita,
        lambda: fallback_supabase(registro))

def atualizar_status_pagamento(mp_payment_id, status, fallback_supabase):
    """Transicao de estado do Pix; retorna True se mudou (B06).

    Maquina de estados de ``aluno/pix.py``: a atualizacao e
    condicional ao status atual (``status__in`` origens
    permitidas), entao webhook repetido/concorrente muda uma
    vez so, terminal nunca regride e aprovado nunca volta a
    pendente. Aprovado carimba ``data_pagamento``; os demais
    status nao apagam carimbo existente. O fallback recebe
    ``_status_atuais`` para aplicar a mesma condicao no Supabase.
    """
    destino = pix_mod.normalizar_status(status)
    origens = pix_mod.origens_permitidas(destino)
    if not origens:
        return False
    agora = timezone.now()
    dados = {"status": destino, "_status_atuais": list(origens),
             "atualizado_em": agora.isoformat()}
    if destino in STATUS_APROVADO:
        dados["data_pagamento"] = agora.isoformat()

    def escrita():
        campos = {"status": destino, "atualizado_em": agora}
        if destino in STATUS_APROVADO:
            campos["data_pagamento"] = agora
        linhas = _filtrar_tenant(
            PagamentoEspelho.objects.using(ALIAS_ERP)).filter(
            mp_payment_id=str(mp_payment_id),
            status__in=origens).update(**campos)
        return bool(linhas)

    resultado = _escrever(
        "pagamento (status)", escrita,
        lambda: fallback_supabase(dados), idempotente=True)
    if isinstance(resultado, bool):
        return resultado
    # Fallback Supabase devolve a resposta do PostgREST: mudou
    # somente se alguma linha casou a condicao de status.
    linhas = getattr(resultado, "data", None)
    if isinstance(linhas, list):
        return bool(linhas)
    return bool(resultado)

def _linha_pagamento_dict(pagamento):
    return {
        "id": pagamento.id,
        "aluno": pagamento.aluno_id,
        "email": pagamento.email,
        "valor": pagamento.valor,
        "status": pagamento.status,
        "mp_payment_id": pagamento.mp_payment_id,
        "qr_code": pagamento.qr_code,
        "qr_code_base64": pagamento.qr_code_base64,
        "criado_em": pagamento.criado_em,
        "academia_id": getattr(pagamento, "academia_id", None),
    }

def registrar_intencao_pix(registro, fallback_supabase):
    """Registra a intencao antes do provedor (B06).

    ``mp_payment_id`` da intencao e deterministico
    (``intencao:<referencia>``) e unico: clique duplo/retry
    encontra a mesma linha em vez de criar outro Pix. Retorna
    ``(linha_dict, criada)``. Falha de insercao ambigua nao cai
    para o fallback (duplicaria a intencao); duplicidade da
    chave unica devolve a linha vencedora.
    """
    registro = _carimbar(dict(registro))

    def escrita():
        agora = timezone.now()
        padroes = {
            "aluno_id": registro["aluno"],
            "email": registro["email"],
            "valor": _decimal(registro["valor"]),
            "status": pix_mod.STATUS_INTENCAO,
            "qr_code": None,
            "qr_code_base64": None,
            "criado_em": agora,
            "atualizado_em": agora,
            "data_pagamento": None,
            "academia_id": registro.get("academia_id"),
        }
        try:
            pagamento, criada = PagamentoEspelho.objects.using(
                ALIAS_ERP).get_or_create(
                    mp_payment_id=str(registro["mp_payment_id"]),
                    defaults=padroes)
        except IntegrityError:
            pagamento = PagamentoEspelho.objects.using(ALIAS_ERP).get(
                mp_payment_id=str(registro["mp_payment_id"]))
            criada = False
        return _linha_pagamento_dict(pagamento), criada

    return _escrever(
        "pagamento (intencao Pix)", escrita,
        lambda: fallback_supabase(registro))

def concluir_intencao_pix(referencia, registro, fallback_supabase):
    """Troca a intencao pelo Pix real do provedor (B06).

    Atualizacao condicional (so a linha ainda em intencao): se
    o webhook chegou antes e ja criou/completou o registro,
    devolve False sem sobrescrever status nem QR.
    """
    registro = _carimbar(dict(registro))
    mp_intencao = pix_mod.mp_id_intencao(referencia)

    def escrita():
        agora = timezone.now()
        linhas = _filtrar_tenant(
            PagamentoEspelho.objects.using(ALIAS_ERP)).filter(
            mp_payment_id=mp_intencao,
            status=pix_mod.STATUS_INTENCAO).update(
            mp_payment_id=str(registro["mp_payment_id"]),
            status=pix_mod.normalizar_status(
                registro.get("status") or "pending"),
            qr_code=registro.get("qr_code"),
            qr_code_base64=registro.get("qr_code_base64"),
            atualizado_em=agora)
        return bool(linhas)

    resultado = _escrever(
        "pagamento (conclusao da intencao)", escrita,
        lambda: fallback_supabase(registro), idempotente=True)
    if isinstance(resultado, bool):
        return resultado
    linhas = getattr(resultado, "data", None)
    return bool(linhas) if isinstance(linhas, list) else bool(resultado)

def liberar_intencao_pix(referencia, fallback_supabase):
    """Apaga intencao que nunca virou Pix (provedor recusou).

    So apaga linha ainda em intencao, sem QR: nada pagavel
    existiu. Idempotente.
    """
    mp_intencao = pix_mod.mp_id_intencao(referencia)

    def escrita():
        apagadas, _ = _filtrar_tenant(
            PagamentoEspelho.objects.using(ALIAS_ERP)).filter(
            mp_payment_id=mp_intencao,
            status=pix_mod.STATUS_INTENCAO).delete()
        return bool(apagadas)

    resultado = _escrever(
        "pagamento (liberar intencao)", escrita,
        lambda: fallback_supabase(mp_intencao), idempotente=True)
    if isinstance(resultado, bool):
        return resultado
    linhas = getattr(resultado, "data", None)
    return bool(linhas) if isinstance(linhas, list) else bool(resultado)
