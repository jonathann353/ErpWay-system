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

    timeout_bruto = str(
        ambiente.get("ERP_DB_CONNECT_TIMEOUT", "10")
    ).strip() or "10"
    try:
        timeout = int(timeout_bruto)
    except ValueError as exc:
        raise ValueError(
            "ERP_DB_CONNECT_TIMEOUT deve ser um numero inteiro."
        ) from exc
    if timeout <= 0:
        raise ValueError("ERP_DB_CONNECT_TIMEOUT deve ser positivo.")

    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": valores["ERP_DB_NAME"],
        "USER": valores["ERP_DB_USER"],
        "PASSWORD": valores["ERP_DB_PASSWORD"],
        "HOST": valores["ERP_DB_HOST"],
        "PORT": porta,
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "sslmode": sslmode,
            "connect_timeout": timeout,
        },
    }
