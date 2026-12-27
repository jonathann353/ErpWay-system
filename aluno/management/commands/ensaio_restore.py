"""Ensaio de restore em banco descartavel provado vazio.

    python manage.py ensaio_restore <backup.dump>            # simulacao
    python manage.py ensaio_restore <backup.dump> --aplicar  # frase exata

Destino vem de ERP_RESTORE_DB_HOST/NAME/USER/PASSWORD (mais
ERP_RESTORE_DB_PORT/SSLMODE/AMBIENTE opcionais), preenchidas so
no terminal ou em arquivo local ignorado pelo Git.

Travas: backup conferido antes; destino diferente da origem
(inclusive mesmo projeto Supabase por pooler/direto); ambiente
de producao recusado; schema public provado vazio na simulacao,
antes da frase e de novo imediatamente antes do pg_restore;
pg_restore sem --clean, transacao unica e --exit-on-error;
pos-checagem ja_aplicadas, 17 de 17 plataforma_* e contagens
agregadas sem dado pessoal. Mede RPO (idade do dump) e RTO
(restore + pos-checagem). Saida segura para colar no chat.
"""

import os
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.db.migrations.loader import MigrationLoader

from ._backup_restore import (
    conectar_destino, config_destino_restore, descrever_banco,
    mesma_origem_destino)
from .bootstrap_banco_vazio import objetos_existentes
from .preparar_migrations_fase1 import TABELAS_PLATAFORMA
from .ritual_migrations import conferir_backup, localizar_ferramenta

FRASE_CONFIRMACAO = "RESTAURAR EM BANCO DESCARTAVEL"
APPS_ESPERADOS = ("admin", "auth", "contenttypes", "sessions",
                  "aluno")
TABELAS_CONTAGEM = (
    "auth_user", "plataforma_academia", "aluno", "instrutor",
    "planos", "pagamentos")


def exigir_destino_vazio(config):
    conexao = conectar_destino(config)
    try:
        with conexao.cursor() as cursor:
            objetos = objetos_existentes(cursor)
    finally:
        conexao.close()
    if objetos:
        raise CommandError(
            "Recusado: o banco descartavel nao esta vazio ("
            + ", ".join(objetos[:20])
            + (f" e mais {len(objetos) - 20}"
               if len(objetos) > 20 else "")
            + "). Ensaio so restaura em banco novo provado "
            "vazio, nunca por cima de staging, producao ou "
            "banco local existente. Nada foi gravado.")
    return objetos


def migrations_esperadas():
    loader = MigrationLoader(connections["default"], load=False)
    loader.load_disk()
    return {
        chave for chave in loader.disk_migrations
        if chave[0] in APPS_ESPERADOS}


def pos_checar(config):
    conexao = conectar_destino(config)
    try:
        with conexao.cursor() as cursor:
            cursor.execute(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public'")
            tabelas = {linha[0] for linha in cursor.fetchall()}
            registros = set()
            if "django_migrations" in tabelas:
                cursor.execute(
                    "SELECT app, name FROM django_migrations")
                registros = {
                    (app, nome) for app, nome in cursor.fetchall()}
            contagens = {}
            for tabela in TABELAS_CONTAGEM:
                if tabela in tabelas:
                    cursor.execute(
                        f'SELECT count(*) FROM "{tabela}"')
                    contagens[tabela] = cursor.fetchone()[0]
    finally:
        conexao.close()
    faltando = migrations_esperadas() - registros
    plataforma = sum(
        tabela in tabelas for tabela in TABELAS_PLATAFORMA)
    return {
        "cenario": "ja_aplicadas" if not faltando else "parar",
        "registros": len(registros),
        "pendentes": sorted(
            f"{app}.{nome}" for app, nome in faltando),
        "plataforma_presentes": plataforma,
        "plataforma_total": len(TABELAS_PLATAFORMA),
        "contagens": contagens,
    }


def restaurar(caminho, config):
    pg_restore = localizar_ferramenta(
        "pg_restore", "ERP_PG_RESTORE")
    # O dump de --schema=public traz CREATE SCHEMA public, mas o
    # banco novo ja nasce com esse schema: restaura o conteudo,
    # sem recriar nem apagar o schema existente.
    listagem = subprocess.run(
        [pg_restore, "--list", str(caminho)],
        capture_output=True, text=True, timeout=300)
    if listagem.returncode != 0:
        raise CommandError(
            "pg_restore --list nao abriu o backup; nada foi "
            "restaurado.")
    linhas = [
        linha for linha in listagem.stdout.splitlines()
        if not re.search(
            r" (SCHEMA|COMMENT|ACL) - (SCHEMA )?public( |$)",
            linha)]
    with tempfile.NamedTemporaryFile(
            "w", suffix=".list", delete=False) as arquivo:
        arquivo.write("\n".join(linhas) + "\n")
        lista = arquivo.name
    opcoes = config.get("OPTIONS") or {}
    ambiente = dict(os.environ)
    ambiente["PGPASSWORD"] = str(config.get("PASSWORD", ""))
    ambiente["PGSSLMODE"] = str(opcoes.get("sslmode", "require"))
    comando = [
        pg_restore,
        "-h", str(config["HOST"]),
        "-p", str(config["PORT"]),
        "-U", str(config["USER"]),
        "-d", str(config["NAME"]),
        "--no-owner", "--no-privileges",
        "--single-transaction", "--exit-on-error",
        "-L", lista,
        str(caminho),
    ]
    try:
        resultado = subprocess.run(
            comando, env=ambiente, capture_output=True,
            text=True, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as exc:
        Path(lista).unlink(missing_ok=True)
        raise CommandError(
            f"pg_restore nao rodou ({exc.__class__.__name__}). "
            "O banco descartavel pode ter ficado pela metade: "
            "apague o projeto descartavel e recomece com outro "
            "vazio; nao restaure por cima.") from exc
    Path(lista).unlink(missing_ok=True)
    if resultado.returncode != 0:
        raise CommandError(
            "pg_restore falhou (codigo "
            f"{resultado.returncode}). O banco descartavel pode "
            "ter ficado pela metade: apague o projeto "
            "descartavel e recomece com outro vazio; nao "
            "restaure por cima.")


def formatar_duracao(segundos):
    if 0 < segundos < 1:
        return "<1s"
    segundos = max(0, int(round(segundos)))
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f"{horas}h{minutos:02d}m{seg:02d}s"
    if minutos:
        return f"{minutos}m{seg:02d}s"
    return f"{seg}s"


class Command(BaseCommand):
    help = (
        "Ensaio de restore de um backup em banco descartavel "
        "provado vazio (ERP_RESTORE_DB_*). Padrao: simulacao; "
        "--aplicar exige a frase exata.")

    def add_arguments(self, parser):
        parser.add_argument("caminho",
                            help="Arquivo .dump do backup_banco")
        parser.add_argument("--aplicar", action="store_true")

    def handle(self, *args, **opcoes):
        caminho = Path(opcoes["caminho"]).expanduser()
        if not caminho.is_file():
            raise CommandError(
                f"Backup nao encontrado: {caminho}. Nada foi "
                "gravado.")
        origem = settings.DATABASES.get("erp")
        if not origem:
            raise CommandError(
                "Alias erp nao configurado (ERP_DB_* da origem "
                "no .env local): sem origem comparavel, o ensaio "
                "nao prova que o destino e outro banco. Nada "
                "foi gravado.")
        destino = config_destino_restore()
        if mesma_origem_destino(origem, destino):
            raise CommandError(
                "Recusado: destino igual a origem ("
                + descrever_banco(destino)
                + "). Ensaio so em banco descartavel separado; "
                "nunca por cima de staging, producao ou local. "
                "Nada foi gravado.")
        conferencia = conferir_backup(caminho)
        idade = max(0, time.time() - caminho.stat().st_mtime)
        self.stdout.write(f"Backup: {caminho.name}")
        self.stdout.write(
            f"tamanho_bytes: {conferencia['tamanho_bytes']}")
        self.stdout.write(f"sha256: {conferencia['sha256']}")
        self.stdout.write(
            "entradas_no_dump: "
            f"{conferencia['entradas']} (pg_restore --list OK)")
        self.stdout.write(
            "Dump de: " + datetime.fromtimestamp(
                caminho.stat().st_mtime, timezone.utc
            ).strftime("%Y-%m-%d %H:%M UTC"))
        self.stdout.write(
            f"RPO (idade do dump): {formatar_duracao(idade)}")
        self.stdout.write(
            f"Origem comparada: {descrever_banco(origem)}")
        self.stdout.write(
            f"Destino descartavel: {descrever_banco(destino)}")
        exigir_destino_vazio(destino)
        self.stdout.write(
            "Destino provado vazio no schema public.")
        if not opcoes["aplicar"]:
            self.stdout.write(
                "SIMULACAO: nada foi restaurado.")
            self.stdout.write(
                "Para aplicar: python manage.py ensaio_restore "
                f'"{caminho}" --aplicar')
            self.stdout.write(
                f'Frase de confirmacao: "{FRASE_CONFIRMACAO}"')
            return
        self.stdout.write("Para restaurar, digite exatamente:")
        self.stdout.write(f"  {FRASE_CONFIRMACAO}")
        try:
            digitado = input("> ")
        except (EOFError, KeyboardInterrupt) as exc:
            raise CommandError(
                "Confirmacao interrompida; nada foi restaurado."
            ) from exc
        if digitado != FRASE_CONFIRMACAO:
            raise CommandError(
                "Frase diferente da exata; nada foi restaurado.")
        exigir_destino_vazio(destino)
        inicio = time.monotonic()
        restaurar(caminho, destino)
        estado = pos_checar(destino)
        rto = time.monotonic() - inicio
        self.stdout.write(
            f"Pos-checagem: cenario {estado['cenario']}; "
            f"registros em django_migrations: "
            f"{estado['registros']}; tabelas plataforma_*: "
            f"{estado['plataforma_presentes']} de "
            f"{estado['plataforma_total']}; pendentes: "
            f"{len(estado['pendentes'])}.")
        for tabela in TABELAS_CONTAGEM:
            if tabela in estado["contagens"]:
                self.stdout.write(
                    f"contagem {tabela}: "
                    f"{estado['contagens'][tabela]}")
        self.stdout.write(
            f"RTO (restore + pos-checagem): "
            f"{formatar_duracao(rto)}")
        if (estado["cenario"] != "ja_aplicadas"
                or estado["pendentes"]
                or estado["plataforma_presentes"]
                != estado["plataforma_total"]
                or len(estado["contagens"])
                != len(TABELAS_CONTAGEM)):
            raise CommandError(
                "Pos-checagem nao fechou em ja_aplicadas. Nao "
                "use esse banco: apague o projeto descartavel, "
                "registre a falha e recomece com outro vazio.")
        self.stdout.write(self.style.SUCCESS(
            "Ensaio de restore conferido: ja_aplicadas, "
            f"{estado['plataforma_total']} de "
            f"{estado['plataforma_total']} plataforma_*. "
            "Aponte o runserver local para esse banco pelo "
            "roteiro, confira /healthz/, dono e academia, e "
            "apague o projeto descartavel depois."))
