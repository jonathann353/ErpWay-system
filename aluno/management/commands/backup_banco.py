"""Backup standalone conferido do alias ``erp``.

    python manage.py backup_banco            # simulacao
    python manage.py backup_banco --aplicar  # pg_dump + conferencia

O arquivo nasce fora do repositorio (``backups-erpway`` ao lado
dele, ou ``--backup-dir``/``ERP_BACKUP_DIR``). A senha vai so no
ambiente do processo filho; a saida mostra origem mascarada,
tamanho, SHA-256 e entradas do dump, segura para colar no chat.

Retencao opcional (``--retencao-semanas 8``): so na pasta padrao,
so arquivos ``backup-erp-*.dump`` regulares, sempre mantendo os
4 mais recentes. Sem a opcao, nada e apagado.
"""

import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ._backup_restore import descrever_banco
from .ritual_migrations import (
    conferir_backup, criar_backup, nome_backup,
    resolver_pasta_backup)

PREFIXO = "backup-erp"
MANTER_MINIMO = 4


def pasta_padrao():
    return (Path(settings.BASE_DIR).resolve().parent
            / "backups-erpway").resolve()


def candidatos_retencao(pasta, semanas, agora=None):
    if semanas <= 0:
        return []
    arquivos = sorted(
        (caminho for caminho in pasta.glob(f"{PREFIXO}-*.dump")
         if caminho.is_file() and not caminho.is_symlink()),
        key=lambda caminho: caminho.stat().st_mtime,
        reverse=True)
    limite = (agora or time.time()) - semanas * 7 * 24 * 3600
    return [
        caminho for caminho in arquivos[MANTER_MINIMO:]
        if caminho.stat().st_mtime < limite]


class Command(BaseCommand):
    help = (
        "Backup pg_dump -Fc conferido do alias erp, fora do "
        "repositorio. Padrao: simulacao; --aplicar grava e "
        "confere tamanho, SHA-256 e pg_restore --list.")

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true")
        parser.add_argument("--backup-dir", default=None)
        parser.add_argument(
            "--retencao-semanas", type=int, default=0,
            help="Apaga backup-erp-*.dump mais velhos que N "
                 "semanas, so na pasta padrao e mantendo os 4 "
                 "mais recentes (padrao: nao apaga nada)")

    def handle(self, *args, **opcoes):
        config = settings.DATABASES.get("erp")
        if not config:
            raise CommandError(
                "Alias erp nao configurado (ERP_DB_* no .env "
                "local). Nada foi gravado.")
        semanas = opcoes["retencao_semanas"]
        if semanas < 0:
            raise CommandError(
                "--retencao-semanas nao pode ser negativo. "
                "Nada foi gravado.")
        pasta = resolver_pasta_backup(opcoes.get("backup_dir"))
        if semanas and pasta != pasta_padrao():
            raise CommandError(
                "Retencao recusada fora da pasta padrao "
                f"({pasta_padrao()}): apagar backup so onde a "
                "automacao sabe o que criou. Nada foi gravado "
                "nem apagado.")
        self.stdout.write(
            f"Origem: {descrever_banco(config)}")
        self.stdout.write(f"Destino: {pasta}")
        self.stdout.write(
            f"Arquivo: {nome_backup(prefixo=PREFIXO)}")
        if not opcoes["aplicar"]:
            candidatos = (
                candidatos_retencao(pasta, semanas)
                if pasta.is_dir() else [])
            self.stdout.write(
                "SIMULACAO: nenhum backup gravado, nada apagado.")
            if semanas:
                self.stdout.write(
                    f"Retencao de {semanas} semana(s) apagaria "
                    f"{len(candidatos)} arquivo(s) antigo(s), "
                    f"mantendo os {MANTER_MINIMO} mais recentes.")
            self.stdout.write(
                "Para gravar: python manage.py backup_banco "
                "--aplicar")
            return
        destino = criar_backup(pasta, config=config,
                               prefixo=PREFIXO)
        try:
            conferencia = conferir_backup(destino)
        except CommandError:
            destino.unlink(missing_ok=True)
            raise
        self.stdout.write(f"Backup: {destino}")
        self.stdout.write(
            f"tamanho_bytes: {conferencia['tamanho_bytes']}")
        self.stdout.write(f"sha256: {conferencia['sha256']}")
        self.stdout.write(
            "entradas_no_dump: "
            f"{conferencia['entradas']} (pg_restore --list OK)")
        if semanas:
            candidatos = candidatos_retencao(pasta, semanas)
            for caminho in candidatos:
                caminho.unlink()
            self.stdout.write(
                f"Retencao: {len(candidatos)} backup(s) antigo(s) "
                f"apagado(s); os {MANTER_MINIMO} mais recentes "
                "ficam sempre.")
        self.stdout.write(self.style.SUCCESS(
            "Backup gravado e conferido. Guarde uma copia fora "
            "desta maquina/provedor; ensaio de restore e com "
            "ensaio_restore em banco descartavel separado."))
