"""Log estruturado (Fase 6): uma linha JSON por evento.

Somente tempo, nivel, logger e mensagem operacional. Padroes
de e-mail e token sao mascarados na mensagem como rede de
seguranca: log de producao nao carrega dado pessoal nem
segredo, mesmo se um chamador futuro descuidar.
"""

import json
import logging
import re
from datetime import datetime, timezone

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_TOKEN = re.compile(
    r"(?i)(token|secret|password|senha|authorization)"
    r"([\"'=:\s]+)[^\s\"',}]+")
_LONGO = re.compile(r"\b[A-Za-z0-9_-]{40,}\b")


def mascarar(texto):
    texto = _EMAIL.sub("[email]", texto or "")
    texto = _TOKEN.sub(r"\1\2[mascarado]", texto)
    return _LONGO.sub("[mascarado]", texto)


class FormatadorJson(logging.Formatter):
    def format(self, registro):
        evento = {
            "ts": datetime.fromtimestamp(
                registro.created, tz=timezone.utc).isoformat(),
            "nivel": registro.levelname,
            "logger": registro.name,
            "mensagem": mascarar(registro.getMessage()),
        }
        if registro.exc_info and registro.exc_info[0] is not None:
            evento["excecao"] = registro.exc_info[0].__name__
        return json.dumps(evento, ensure_ascii=False)
