"""Configuracao da conexao ORM com o PostgreSQL do ERP.

A conexao fica no alias ``erp`` e so existe quando todas as variaveis
obrigatorias estao preenchidas. Sem elas, o projeto continua usando o
SQLite local no alias ``default`` e nenhuma tela muda de comportamento.
"""

VARIAVEIS_OBRIGATORIAS = (
    "ERP_DB_HOST",
    "ERP_DB_NAME",
    "ERP_DB_USER",
    "ERP_DB_PASSWORD",
)

SSLMODES_VALIDOS = {
    "disable",
    "allow",
    "prefer",
    "require",
    "verify-ca",
    "verify-full",
}


def montar_configuracao_banco_erp(ambiente):
    """Retorna a configuracao do alias ``erp`` ou ``None`` se incompleta."""
    valores = {
        nome: str(ambiente.get(nome, "")).strip()
        for nome in VARIAVEIS_OBRIGATORIAS
    }
    if not all(valores.values()):
        return None

    porta_bruta = str(ambiente.get("ERP_DB_PORT", "5432")).strip() or "5432"
    try:
        porta = int(porta_bruta)
    except ValueError as exc:
        raise ValueError("ERP_DB_PORT deve ser um numero inteiro.") from exc
    if not 1 <= porta <= 65535:
        raise ValueError("ERP_DB_PORT deve estar entre 1 e 65535.")

    sslmode = str(ambiente.get("ERP_DB_SSLMODE", "require")).strip().lower()
    if sslmode not in SSLMODES_VALIDOS:
        raise ValueError("ERP_DB_SSLMODE invalido.")

    def inteiro(nome, padrao, minimo, maximo=None):
        bruto = str(ambiente.get(nome, str(padrao))).strip() or str(padrao)
        try:
            valor = int(bruto)
        except ValueError as exc:
            raise ValueError(f"{nome} deve ser um numero inteiro.") from exc
        if valor < minimo or (maximo is not None and valor > maximo):
            raise ValueError(f"{nome} fora do intervalo permitido.")
        return valor

    timeout = inteiro("ERP_DB_CONNECT_TIMEOUT", 10, 1, 60)
    # Reuso curto: CONN_MAX_AGE=0 abria uma conexao TLS nova por
    # consulta/thread e estourava o pooler em rajada (2026-12-24).
    conn_max_age = inteiro("ERP_DB_CONN_MAX_AGE", 60, 0, 600)

    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": valores["ERP_DB_NAME"],
        "USER": valores["ERP_DB_USER"],
        "PASSWORD": valores["ERP_DB_PASSWORD"],
        "HOST": valores["ERP_DB_HOST"],
        "PORT": porta,
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "sslmode": sslmode,
            "connect_timeout": timeout,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
        },
    }
