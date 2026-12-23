"""Verificacao de backup somente leitura (Fase 6).

Confere existencia, tamanho e SHA-256 do arquivo e, se for
dump do PostgreSQL e o pg_restore estiver instalado, lista o
conteudo (pg_restore --list) contando as entradas. Nunca
restaura nada e nunca toca em banco: o ensaio de restauracao
e em banco efemero de teste, pelo roteiro em docs/fase6/.
"""

import hashlib
import shutil
import subprocess
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = ("Verifica um backup (tamanho, SHA-256 e lista do "
            "pg_restore) sem restaurar nada")

    def add_arguments(self, parser):
        parser.add_argument("caminho",
                            help="Caminho do arquivo de backup")

    def handle(self, *args, **opcoes):
        caminho = Path(opcoes["caminho"]).expanduser()
        if not caminho.is_file():
            raise CommandError(
                f"Backup nao encontrado: {caminho}")
        tamanho = caminho.stat().st_size
        if tamanho == 0:
            raise CommandError("Backup vazio (0 bytes).")
        resumo = hashlib.sha256()
        with caminho.open("rb") as arquivo:
            for bloco in iter(lambda: arquivo.read(1024 * 1024),
                              b""):
                resumo.update(bloco)
        self.stdout.write(f"arquivo: {caminho.name}")
        self.stdout.write(f"tamanho_bytes: {tamanho}")
        self.stdout.write(f"sha256: {resumo.hexdigest()}")

        pg_restore = shutil.which("pg_restore")
        if not pg_restore:
            self.stdout.write(
                "pg_restore nao encontrado: lista do dump nao "
                "conferida. Instale o cliente PostgreSQL e "
                "rode de novo antes de confiar no backup.")
            return
        resultado = subprocess.run(
            [pg_restore, "--list", str(caminho)],
            capture_output=True, text=True, timeout=120)
        if resultado.returncode != 0:
            raise CommandError(
                "pg_restore --list nao abriu o arquivo: nao e "
                "um dump valido ou esta corrompido.")
        entradas = [
            linha for linha in resultado.stdout.splitlines()
            if linha.strip() and not linha.startswith(";")]
        self.stdout.write(
            f"entradas_no_dump: {len(entradas)}")
        self.stdout.write(
            "Backup legivel. Restauracao de ensaio somente em "
            "banco efemero de teste (docs/fase6/), nunca no "
            "banco real.")
