"""Travas compartilhadas de backup e ensaio de restore.

Nenhuma funcao daqui imprime senha, URL com credencial ou dado
pessoal. Configuracoes sao dicts no formato de DATABASES.
"""

import os
import re

from django.core.management.base import CommandError

VARIAVEIS_RESTORE = (
    "ERP_RESTORE_DB_HOST",
    "ERP_RESTORE_DB_NAME",
    "ERP_RESTORE_DB_USER",
    "ERP_RESTORE_DB_PASSWORD",
)
SSLMODES_VALIDOS = {
    "disable", "allow", "prefer", "require", "verify-ca",
    "verify-full",
}
AMBIENTES_RESTORE_OK = {
    "ensaio", "teste", "descartavel", "desenvolvimento",
}


def _mascarar(valor):
    valor = str(valor or "")
    if len(valor) <= 4:
        return "***"
    return valor[:2] + "***" + valor[-2:]


def referencia_supabase(config):
    """Project ref do Supabase, quando identificavel sem segredo."""
    usuario = str(config.get("USER", ""))
    if usuario.startswith("postgres.") and len(usuario) > 9:
        return usuario.split(".", 1)[1].lower()
    host = str(config.get("HOST", "")).lower()
    achado = re.match(r"db\.([a-z0-9]+)\.supabase\.co$", host)
    return achado.group(1) if achado else ""


def descrever_banco(config):
    """Identidade comparavel e mascarada de um banco."""
    host = str(config.get("HOST", "")).strip().lower()
    if host.endswith(".pooler.supabase.com"):
        host_mostrado = "***.pooler.supabase.com"
    elif host.startswith("db.") and host.endswith(".supabase.co"):
        host_mostrado = "db.***.supabase.co"
    else:
        host_mostrado = host or "?"
    usuario = str(config.get("USER", ""))
    if usuario.startswith("postgres."):
        usuario_mostrado = "postgres." + _mascarar(
            usuario.split(".", 1)[1])
    else:
        usuario_mostrado = _mascarar(usuario)
    return (
        f"banco {config.get('NAME', '?')} em {host_mostrado}:"
        f"{config.get('PORT', 5432)} como {usuario_mostrado}")


def mesma_origem_destino(origem, destino):
    ref_origem = referencia_supabase(origem)
    ref_destino = referencia_supabase(destino)
    if ref_origem and ref_destino:
        # Pooler Supabase: host/banco iguais com refs diferentes
        # sao projetos diferentes; ref igual e o mesmo banco.
        return ref_origem == ref_destino
    return (
        str(origem.get("HOST", "")).strip().lower()
        == str(destino.get("HOST", "")).strip().lower()
        and str(origem.get("PORT", 5432))
        == str(destino.get("PORT", 5432))
        and str(origem.get("NAME", "")).strip().lower()
        == str(destino.get("NAME", "")).strip().lower())


def config_destino_restore(ambiente=None):
    ambiente = os.environ if ambiente is None else ambiente
    valores = {
        nome: str(ambiente.get(nome, "")).strip()
        for nome in VARIAVEIS_RESTORE
    }
    faltando = [nome for nome, valor in valores.items() if not valor]
    if faltando:
        raise CommandError(
            "Destino do ensaio nao configurado; faltam as "
            "variaveis " + ", ".join(faltando) + ". Preencha so "
            "no terminal ou em arquivo local ignorado pelo Git. "
            "Nada foi lido nem gravado no destino.")
    ambiente_restore = str(
        ambiente.get("ERP_RESTORE_AMBIENTE", "ensaio")
    ).strip().lower()
    if ambiente_restore not in AMBIENTES_RESTORE_OK:
        raise CommandError(
            "Recusado: ERP_RESTORE_AMBIENTE precisa ser ensaio, "
            "teste, descartavel ou desenvolvimento. Restore de "
            "ensaio nunca aponta para producao. Nada foi gravado.")
    try:
        porta = int(str(
            ambiente.get("ERP_RESTORE_DB_PORT", "5432")).strip()
            or "5432")
    except ValueError as exc:
        raise CommandError(
            "ERP_RESTORE_DB_PORT deve ser um numero inteiro. "
            "Nada foi gravado.") from exc
    if not 1 <= porta <= 65535:
        raise CommandError(
            "ERP_RESTORE_DB_PORT fora do intervalo permitido. "
            "Nada foi gravado.")
    sslmode = str(ambiente.get(
        "ERP_RESTORE_DB_SSLMODE", "require")).strip().lower()
    if sslmode not in SSLMODES_VALIDOS:
        raise CommandError(
            "ERP_RESTORE_DB_SSLMODE invalido. Nada foi gravado.")
    config = {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": valores["ERP_RESTORE_DB_HOST"],
        "PORT": porta,
        "NAME": valores["ERP_RESTORE_DB_NAME"],
        "USER": valores["ERP_RESTORE_DB_USER"],
        "PASSWORD": valores["ERP_RESTORE_DB_PASSWORD"],
        "OPTIONS": {"sslmode": sslmode, "connect_timeout": 10},
    }
    texto = " ".join(
        str(config[chave]).lower()
        for chave in ("HOST", "NAME", "USER"))
    if "producao" in texto or "production" in texto:
        raise CommandError(
            "Recusado: o destino se declara de producao. Ensaio "
            "de restore so em banco descartavel separado. Nada "
            "foi gravado.")
    return config


def conectar_destino(config):
    """Conexao psycopg ao destino; erro sem detalhe nem segredo."""
    try:
        import psycopg
    except ImportError as exc:
        raise CommandError(
            "psycopg nao instalado; rode pip install -r "
            "requirements.txt. Nada foi gravado.") from exc
    opcoes = config.get("OPTIONS") or {}
    try:
        return psycopg.connect(
            host=config["HOST"], port=config["PORT"],
            dbname=config["NAME"], user=config["USER"],
            password=config["PASSWORD"],
            sslmode=opcoes.get("sslmode", "require"),
            connect_timeout=opcoes.get("connect_timeout", 10),
            autocommit=True)
    except Exception as exc:
        raise CommandError(
            "Nao foi possivel conectar ao banco descartavel "
            f"({exc.__class__.__name__}). Confira as variaveis "
            "ERP_RESTORE_DB_* no terminal/arquivo local, sem "
            "colar valores no chat. Nada foi gravado.") from exc
