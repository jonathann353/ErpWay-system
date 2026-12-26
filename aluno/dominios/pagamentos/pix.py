"""Pix manual idempotente e reconciliavel (B06).

A mensalidade de um aluno numa competencia tem uma referencia
deterministica: mesma academia + aluno + competencia + plano +
valor geram sempre a mesma ``external_reference`` e a mesma chave
de idempotencia no Mercado Pago. Clique duplo, retry de rede e
reenvio do webhook caem no mesmo Pix -- nunca em dois QR pagaveis
da mesma mensalidade.

Antes de chamar o provedor, a intencao e registrada localmente
com ``mp_payment_id = "intencao:<referencia>"``: a unicidade de
``mp_payment_id`` e a trava transacional (ORM e fallback Supabase
gravam no mesmo banco). Se o QR nasce no provedor e a conclusao
local falha, a referencia deterministica permite ao webhook
reconciliar o registro no tenant certo, conferindo valor/aluno
contra os dados verificados do provedor -- nunca aprovando so
pelo payload recebido.

Maquina de estados: intencao -> pendente -> aprovado/cancelado/
expirado/recusado. Terminal nao regride; repetir a mesma
transicao e idempotente e nao notifica de novo.
"""

import re
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.utils import timezone

FUSO = ZoneInfo("America/Sao_Paulo")

STATUS_INTENCAO = "intencao"

# H04: intencao sem QR so pode ser "geracao em andamento" por
# este prazo. Passado o TTL, ela e orfa (crash/timeout entre a
# intencao e o provedor) e a proxima tentativa reconcilia com o
# provedor antes de liberar ou adotar -- nunca trava a
# mensalidade para sempre, nunca libera sem conferir.
TTL_INTENCAO_SEGUNDOS = 120
STATUS_PENDENTES = ("pending", "in_process")
STATUS_APROVADO = ("approved", "aprovado")
STATUS_CANCELADO = ("cancelled", "canceled", "cancelado")
STATUS_EXPIRADO = ("expired", "expirado")
STATUS_RECUSADO = ("rejected", "recusado")
STATUS_TERMINAIS = (
    STATUS_APROVADO + STATUS_CANCELADO + STATUS_EXPIRADO
    + STATUS_RECUSADO)

_CANONICO = {
    "aprovado": "approved",
    "cancelado": "cancelled",
    "canceled": "cancelled",
    "expirado": "expired",
    "recusado": "rejected",
}

# Transicoes permitidas: destino -> origens aceitas. Qualquer
# outra combinacao (terminal regredindo, pendente voltando) e
# recusada pela atualizacao condicional.
TRANSICOES = {
    "pending": (STATUS_INTENCAO,),
    "in_process": (STATUS_INTENCAO,) + STATUS_PENDENTES,
    "approved": (STATUS_INTENCAO,) + STATUS_PENDENTES,
    "cancelled": (STATUS_INTENCAO,) + STATUS_PENDENTES,
    "expired": (STATUS_INTENCAO,) + STATUS_PENDENTES,
    "rejected": (STATUS_INTENCAO,) + STATUS_PENDENTES,
}

_REFERENCIA_RE = re.compile(
    r"^erpway-v1-(\d+)-(\d+)-(\d{6})-(\d+)-(\d+)(?:-g(\d+))?$")


def normalizar_status(status):
    bruto = str(status or "").strip().lower()
    return _CANONICO.get(bruto, bruto)


def eh_pendente(status):
    return normalizar_status(status) in STATUS_PENDENTES


def eh_aprovado(status):
    return normalizar_status(status) in STATUS_APROVADO


def eh_terminal(status):
    return normalizar_status(status) in STATUS_TERMINAIS


def origens_permitidas(destino):
    """Status atuais aceitos para chegar em ``destino``.

    Inclui as grafias legadas (aprovado/cancelado...) para a
    atualizacao condicional casar linhas antigas. Destino fora
    da maquina devolve tupla vazia: nada muda.
    """
    destino = normalizar_status(destino)
    origens = TRANSICOES.get(destino, ())
    grafias = []
    for origem in origens:
        grafias.append(origem)
        for legado, canonico in _CANONICO.items():
            if canonico == origem:
                grafias.append(legado)
    return tuple(dict.fromkeys(grafias))


def competencia_atual(agora=None):
    """Competencia da mensalidade: AAAAMM no fuso da academia."""
    agora = agora or timezone.now()
    return agora.astimezone(FUSO).strftime("%Y%m")


def centavos(valor):
    try:
        return int((Decimal(str(valor)) * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        return 0


def referencia(academia_id, cod_aluno, competencia, cod_plano, valor,
               geracao=0):
    """Referencia deterministica da mensalidade (sem dado pessoal).

    ``geracao`` so avanca quando a tentativa anterior da mesma
    mensalidade terminou cancelada/expirada/recusada: a chave de
    idempotencia do provedor nunca e reutilizada para um Pix novo
    depois de um terminal, mas clique duplo concorrente enxerga
    a mesma geracao e cai no mesmo Pix.
    """
    base = (
        f"erpway-v1-{int(academia_id or 0)}-{int(cod_aluno)}-"
        f"{competencia}-{int(cod_plano or 0)}-{centavos(valor)}")
    return f"{base}-g{int(geracao)}" if geracao else base


def chave_idempotencia(referencia_externa):
    """UUID deterministico: retry usa a mesma chave no provedor."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, referencia_externa))


def mp_id_intencao(referencia_externa):
    return f"intencao:{referencia_externa}"


def interpretar_referencia(texto):
    """Dict da referencia deterministica, ou None se nao for nossa."""
    casamento = _REFERENCIA_RE.match(str(texto or "").strip())
    if not casamento:
        return None
    academia, aluno, competencia, plano, valor_centavos, geracao = (
        casamento.groups())
    return {
        "academia_id": int(academia) or None,
        "cod_aluno": int(aluno),
        "competencia": competencia,
        "cod_plano": int(plano) or None,
        "valor": Decimal(valor_centavos) / 100,
        "geracao": int(geracao or 0),
    }


def mesma_competencia(linha, competencia):
    """True se o pagamento local pertence a competencia AAAAMM.

    Sem coluna de competencia no schema atual, a competencia do
    registro e o mes de ``criado_em`` no fuso local. Registro sem
    data nao prova competencia: nao bloqueia nem libera sozinho.
    """
    criado = linha.get("criado_em")
    if criado is None:
        return False
    if isinstance(criado, str):
        texto = criado[:7].replace("-", "")
        return texto == competencia
    try:
        return criado.astimezone(FUSO).strftime("%Y%m") == competencia
    except (AttributeError, ValueError):
        return False


def mascarar_id(valor):
    """Id mascarado para comando/log: nunca o id inteiro."""
    texto = str(valor or "")
    if len(texto) <= 4:
        return "****"
    return f"{texto[:2]}***{texto[-2:]}"



def referencia_da_intencao(mp_payment_id):
    """Referencia externa embutida no id da intencao, ou None."""
    texto = str(mp_payment_id or "")
    prefixo = "intencao:"
    if not texto.startswith(prefixo):
        return None
    referencia_externa = texto[len(prefixo):]
    return referencia_externa or None


def _instante(valor):
    if isinstance(valor, datetime):
        instante = valor
    elif isinstance(valor, str) and valor.strip():
        try:
            instante = datetime.fromisoformat(
                valor.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=FUSO)
    return instante


def intencao_expirada(linha, agora=None):
    """True se a intencao passou do TTL (ou nao prova frescor).

    Sem ``criado_em`` legivel a intencao nao pode se passar por
    geracao em andamento: reconcilia com o provedor.
    """
    criado = _instante((linha or {}).get("criado_em"))
    if criado is None:
        return True
    agora = agora or timezone.now()
    return criado <= agora - timedelta(
        seconds=TTL_INTENCAO_SEGUNDOS)
