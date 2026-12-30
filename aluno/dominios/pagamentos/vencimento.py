"""Dia de vencimento da mensalidade: uma fonte so.

Regra (Jonathan, 2026-12-30): a academia define o padrao no
painel do dono (aniversario da matricula ou dia fixo do mes) e
cada aluno pode ter o seu dia, registrado junto do plano no
cadastro/edicao do admin. Dia proprio do aluno manda; sem dia
proprio (nulo), vale o padrao da academia. O aluno nao escolhe
o vencimento no checkout: o servidor resolve aqui.
"""

import calendar
import logging
import re
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

# Sem dia proprio, sem dia fixo e sem data de matricula
# conhecida (legado/importado): dia historico do sistema.
DIA_LEGADO = 10


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def dia_valido(valor):
    """Dia do mes 1-31 ou None (vazio/invalido nao inventa)."""
    try:
        dia = int(str(valor).strip())
    except (TypeError, ValueError, AttributeError):
        return None
    return dia if 1 <= dia <= 31 else None


def config_academia(academia_id=None, academia=None):
    """Configuracao efetiva da academia (padroes se ilegivel)."""
    from ..plataforma.plataforma import configuracao_academia
    if academia is not None:
        try:
            return academia.configuracao_efetiva()
        except Exception:
            logger.exception("Config da academia ilegivel")
            return configuracao_academia()
    if academia_id:
        try:
            from ...models_plataforma import Academia
            obj = (Academia.objects.using(_alias())
                   .filter(pk=academia_id).first())
            if obj is not None:
                return obj.configuracao_efetiva()
        except Exception:
            logger.exception("Config da academia ilegivel")
    return configuracao_academia()


def _dia_matricula(linha):
    for campo in ("data_cadastro", "criado_em", "created_at",
                  "data_matricula"):
        bruto = (linha or {}).get(campo)
        if not bruto:
            continue
        if isinstance(bruto, (date, datetime)):
            return bruto.day
        achado = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(bruto))
        if achado:
            return int(achado.group(3))
        achado = re.match(r"(\d{2})/(\d{2})/(\d{4})", str(bruto))
        if achado:
            return int(achado.group(1))
    return None


def dia_padrao(config, linha=None, hoje=None, matricula_hoje=False):
    """Dia que a regra da academia da para este aluno.

    ``matricula_hoje`` e o cadastro novo: aniversario da
    matricula e o dia de hoje, pre-preenchido no formulario.
    """
    config = config or {}
    if config.get("vencimento") == "dia_fixo":
        return dia_valido(config.get("vencimento_dia_fixo")) \
            or DIA_LEGADO
    if matricula_hoje:
        return (hoje or timezone.localdate()).day
    return _dia_matricula(linha) or DIA_LEGADO


def dia_efetivo(linha, config=None, hoje=None):
    """Dia proprio do aluno, senao o padrao da academia."""
    proprio = dia_valido((linha or {}).get("dia_vencimento"))
    if proprio:
        return proprio
    return dia_padrao(config, linha=linha, hoje=hoje)


def proximo_vencimento(dia, hoje=None, incluir_hoje=True):
    """Proxima data no dia do vencimento (mes curto ajusta).

    Dia 31 em fevereiro vence no ultimo dia do mes, sem
    empurrar o mes seguinte. Com ``incluir_hoje``, dia igual a
    hoje vence hoje (cobrar hoje e possivel); o avanco de ciclo
    usa ``incluir_hoje=False`` para nao repetir a mesma data.
    """
    hoje = hoje or timezone.localdate()
    dia = dia_valido(dia) or DIA_LEGADO

    def no_mes(ano, mes):
        ultimo = calendar.monthrange(ano, mes)[1]
        return date(ano, mes, min(dia, ultimo))

    candidato = no_mes(hoje.year, hoje.month)
    if candidato < hoje or (candidato == hoje
                            and not incluir_hoje):
        ano, mes = ((hoje.year + 1, 1) if hoje.month == 12
                    else (hoje.year, hoje.month + 1))
        candidato = no_mes(ano, mes)
    return candidato


def inicio_assinatura_iso(vencimento, agora=None):
    """Instante da primeira cobranca recorrente (ISO com fuso).

    Meio-dia do vencimento, mas nunca no passado: o provedor
    recusa ``start_date`` passado ("cannot be a past date") e
    vencimento hoje autorizado a tarde cairia nisso. Nesse
    caso comeca daqui a pouco, ainda hoje (perto da meia-noite,
    nos primeiros minutos do dia seguinte).
    """
    fuso = timezone.get_current_timezone()
    alvo = datetime.combine(vencimento, time(12, 0), tzinfo=fuso)
    agora_local = timezone.localtime(agora or timezone.now())
    if alvo <= agora_local:
        alvo = agora_local + timedelta(minutes=10)
    return alvo.isoformat(timespec="milliseconds")
