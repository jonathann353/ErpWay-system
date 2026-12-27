"""Ritual de migrations automatizado, num comando so.

Substitui a sequencia manual (pre-checagem, plano, backup
conferido, autorizacao, migrate, pos-checagem) por:

    python manage.py ritual_migrations            # simulacao
    python manage.py ritual_migrations --aplicar  # ritual real

Simulacao e o padrao: le o cenario (somente leitura), mostra o
plano de pendentes, onde o backup nasceria e a frase de
confirmacao, sem gravar backup e sem aplicar nada.

Com ``--aplicar``, nesta ordem, parando na primeira falha sem
aplicar nada:

1. Pre-checagem (``preparar_migrations_fase1.coletar_estado``):
   cenario ``parar`` ou ``pronto_registrar_internas`` (registro
   --fake das internas) nao entra na automacao: revisao manual.
2. Plano: pendentes precisam ser o trecho final exato das
   migrations do app aluno e casar com o cenario.
3. Backup ``pg_dump -Fc`` do alias ``erp`` para pasta FORA do
   repositorio (padrao: ``backups-erpway`` ao lado do repo;
   ``--backup-dir`` ou ``ERP_BACKUP_DIR`` mudam). Host, usuario,
   banco e porta vem do ambiente (``ERP_DB_*``); a senha vai so
   no ambiente do processo filho (``PGPASSWORD``), nunca em
   argumento, log ou tela.
4. Conferencia do backup: tamanho > 0, SHA-256 e
   ``pg_restore --list`` abrindo com ``django_migrations`` e
   ``auth_user`` dentro. Sem pg_restore, para: backup nao
   conferido nao autoriza migrate.
5. Confirmacao digitada exata (frase com as migrations
   pendentes). Qualquer outra coisa cancela sem aplicar; o
   backup conferido fica guardado.
6. ``migrate aluno --database=erp`` (nunca sem o alias).
7. Pos-checagem com a mesma classificacao: cenario precisa
   virar ``ja_aplicadas``, sem pendentes e com todas as tabelas
   ``plataforma_*`` presentes.

Ferramentas do PostgreSQL: procuradas no PATH, em
``ERP_PG_DUMP``/``ERP_PG_RESTORE`` (caminho completo) e, no
Windows, em ``Program Files\\PostgreSQL\\*\\bin``. Funciona igual
no Git Bash e no PowerShell: e um comando Python so.
"""

import hashlib
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from .preparar_migrations_fase1 import (
    MIGRATIONS_ALUNO,
    TABELAS_PLATAFORMA,
    coletar_estado,
)

CENARIOS_AUTOMATIZAVEIS = {"pronto_aluno"} | {
    f"pronto_{nome[:4]}" for nome in MIGRATIONS_ALUNO}


def frase_confirmacao(pendentes):
    numeros = " ".join(nome[:4] for nome in pendentes)
    return f"APLICAR MIGRATIONS {numeros}"


def validar_plano(estado):
    """Confere cenario x pendentes. Levanta CommandError p/ parar."""
    cenario = estado["cenario"]
    pendentes = list(estado["pendentes"])
    if cenario == "parar":
        motivos = "; ".join(estado.get("motivos") or ["sem motivo"])
        raise CommandError(
            f"Pre-checagem mandou parar ({motivos}). Nada foi "
            "aplicado; revise com docs/fase1/aplicar-migrations.md.")
    if cenario == "pronto_registrar_internas":
        raise CommandError(
            "Cenario pronto_registrar_internas nao entra na "
            "automacao: registrar as internas com --fake e etapa "
            "manual do roteiro. Nada foi aplicado.")
    if cenario == "ja_aplicadas":
        if pendentes:
            raise CommandError(
                "Cenario ja_aplicadas mas ha pendentes ("
                + ", ".join(pendentes)
                + "); estado divergente, nada foi aplicado.")
        return pendentes
    if cenario not in CENARIOS_AUTOMATIZAVEIS:
        raise CommandError(
            f"Cenario desconhecido ({cenario}); nada foi aplicado.")
    if not pendentes:
        raise CommandError(
            f"Cenario {cenario} sem migrations pendentes; estado "
            "divergente, nada foi aplicado.")
    # Pendentes = trecho final exato da sequencia conhecida (ou do
    # disco, se uma migration nova ja entrou no repo).
    sequencia = list(estado.get("migrations_aluno_disco")
                     or MIGRATIONS_ALUNO)
    if pendentes != sequencia[len(sequencia) - len(pendentes):]:
        raise CommandError(
            "Pendentes fora da sequencia esperada ("
            + ", ".join(pendentes)
            + "); nada foi aplicado.")
    primeira = pendentes[0][:4]
    esperado = ("pronto_aluno" if pendentes == sequencia
                else f"pronto_{primeira}")
    if cenario != esperado and not (
            cenario == "pronto_aluno" and esperado == "pronto_aluno"):
        raise CommandError(
            f"Cenario {cenario} nao casa com a primeira pendente "
            f"{pendentes[0]} (esperado {esperado}); nada foi "
            "aplicado.")
    return pendentes


def resolver_pasta_backup(opcao=None):
    """Pasta do backup: fora do repositorio, sempre."""
    bruto = (opcao or os.environ.get("ERP_BACKUP_DIR", "")).strip()
    base = Path(settings.BASE_DIR).resolve()
    if bruto:
        pasta = Path(bruto).expanduser()
        if not pasta.is_absolute():
            pasta = base.parent / pasta
        pasta = pasta.resolve()
    else:
        pasta = (base.parent / "backups-erpway").resolve()
    if pasta == base or base in pasta.parents:
        raise CommandError(
            "Pasta de backup dentro do repositorio e recusada: "
            "backup contem dados e fica fora do repo. Use "
            "--backup-dir ou ERP_BACKUP_DIR fora dele. Nada foi "
            "aplicado.")
    if (pasta / ".git").exists():
        raise CommandError(
            "Pasta de backup e raiz de outro repositorio Git; "
            "escolha uma pasta fora de repositorios. Nada foi "
            "aplicado.")
    return pasta


def localizar_ferramenta(nome, variavel_env):
    """Acha pg_dump/pg_restore: env, PATH ou Program Files."""
    bruto = os.environ.get(variavel_env, "").strip()
    if bruto:
        caminho = Path(bruto).expanduser()
        if caminho.is_file():
            return str(caminho)
        raise CommandError(
            f"{variavel_env} aponta para arquivo inexistente; "
            "corrija o caminho no .env local. Nada foi aplicado.")
    achado = shutil.which(nome) or shutil.which(nome + ".exe")
    if achado:
        return achado
    if os.name == "nt":
        for raiz in (os.environ.get("ProgramFiles", ""),
                     os.environ.get("ProgramFiles(x86)", "")):
            if not raiz:
                continue
            candidatos = sorted(
                Path(raiz).glob(f"PostgreSQL/*/bin/{nome}.exe"),
                reverse=True)
            if candidatos:
                return str(candidatos[0])
    raise CommandError(
        f"{nome} nao encontrado no PATH nem no Program Files. "
        f"Instale o cliente PostgreSQL ou aponte {variavel_env} "
        "para o caminho completo no .env local. Nada foi "
        "aplicado.")


def nome_backup(agora=None, prefixo="backup-antes-migrations"):
    carimbo = (agora or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"{prefixo}-{carimbo}.dump"


def criar_backup(pasta, agora=None, config=None,
                 prefixo="backup-antes-migrations"):
    """pg_dump -Fc do alias erp; senha so no ambiente do filho."""
    config = config or settings.DATABASES.get("erp")
    if not config:
        raise CommandError(
            "Alias erp nao configurado (ERP_DB_* no .env local); "
            "sem backup, sem migrate. Nada foi aplicado.")
    pg_dump = localizar_ferramenta("pg_dump", "ERP_PG_DUMP")
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / nome_backup(agora, prefixo)
    contador = 1
    while destino.exists():
        destino = pasta / (
            nome_backup(agora, prefixo)[:-5] + f"-{contador}.dump")
        contador += 1
    opcoes = config.get("OPTIONS") or {}
    ambiente = dict(os.environ)
    ambiente["PGPASSWORD"] = str(config.get("PASSWORD", ""))
    ambiente["PGSSLMODE"] = str(opcoes.get("sslmode", "require"))
    comando = [
        pg_dump,
        "-h", str(config.get("HOST", "")),
        "-p", str(config.get("PORT", 5432)),
        "-U", str(config.get("USER", "")),
        "-d", str(config.get("NAME", "")),
        "-Fc", "--schema=public",
        "--no-owner", "--no-privileges",
        "-f", str(destino),
    ]
    try:
        resultado = subprocess.run(
            comando, env=ambiente, capture_output=True,
            text=True, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as exc:
        destino.unlink(missing_ok=True)
        raise CommandError(
            f"pg_dump nao rodou ({exc.__class__.__name__}); sem "
            "backup conferido, nada foi aplicado.") from exc
    if resultado.returncode != 0:
        destino.unlink(missing_ok=True)
        raise CommandError(
            "pg_dump falhou (codigo "
            f"{resultado.returncode}); confira ERP_DB_* no .env "
            "local. Sem backup conferido, nada foi aplicado.")
    if not destino.is_file() or destino.stat().st_size == 0:
        destino.unlink(missing_ok=True)
        raise CommandError(
            "pg_dump terminou sem arquivo util; nada foi "
            "aplicado.")
    return destino


def conferir_backup(caminho):
    """Tamanho, SHA-256 e pg_restore --list com tabelas-chave."""
    caminho = Path(caminho)
    tamanho = caminho.stat().st_size
    if tamanho == 0:
        raise CommandError(
            "Backup vazio (0 bytes); nada foi aplicado.")
    resumo = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            resumo.update(bloco)
    pg_restore = localizar_ferramenta("pg_restore", "ERP_PG_RESTORE")
    try:
        resultado = subprocess.run(
            [pg_restore, "--list", str(caminho)],
            capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CommandError(
            f"pg_restore nao rodou ({exc.__class__.__name__}); "
            "backup nao conferido, nada foi aplicado.") from exc
    if resultado.returncode != 0:
        raise CommandError(
            "pg_restore --list nao abriu o backup (dump invalido "
            "ou corrompido); nada foi aplicado.")
    entradas = [
        linha for linha in resultado.stdout.splitlines()
        if linha.strip() and not linha.startswith(";")]
    texto = resultado.stdout
    faltando = [t for t in ("django_migrations", "auth_user")
                if t not in texto]
    if not entradas or faltando:
        raise CommandError(
            "Backup abre mas nao contem "
            + ", ".join(faltando or ["entradas"])
            + "; nao e o banco esperado, nada foi aplicado.")
    return {
        "tamanho_bytes": tamanho,
        "sha256": resumo.hexdigest(),
        "entradas": len(entradas),
    }


def aplicar_migrate():
    call_command("migrate", "aluno", database="erp",
                 interactive=False)


class Command(BaseCommand):
    help = (
        "Ritual de migrations num comando: pre-checagem, plano, "
        "backup conferido fora do repo, confirmacao digitada, "
        "migrate aluno --database=erp e pos-checagem. Sem "
        "--aplicar e so simulacao.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--aplicar", action="store_true",
            help="Executa o ritual de verdade (padrao: simulacao)")
        parser.add_argument(
            "--backup-dir", default=None,
            help="Pasta do backup, fora do repositorio "
                 "(padrao: backups-erpway ao lado do repo, ou "
                 "ERP_BACKUP_DIR)")

    def _mostrar_estado(self, rotulo, estado):
        self.stdout.write(f"{rotulo}: cenario {estado['cenario']}")
        self.stdout.write(
            "Registros em django_migrations: "
            f"{len(estado['registros'])}; tabelas plataforma_*: "
            f"{estado['tabelas_plataforma_presentes']} de "
            f"{estado['tabelas_plataforma_total']}.")

    def handle(self, *args, **opcoes):
        aplicar = opcoes["aplicar"]
        estado = coletar_estado()
        self._mostrar_estado("Pre-checagem", estado)
        pendentes = validar_plano(estado)
        if estado["cenario"] == "ja_aplicadas":
            self.stdout.write(self.style.SUCCESS(
                "Nenhuma migration pendente; nada a fazer."))
            return
        self.stdout.write("Plano (nesta ordem):")
        for nome in pendentes:
            self.stdout.write(f"  aluno.{nome}")
        pasta = resolver_pasta_backup(opcoes.get("backup_dir"))
        frase = frase_confirmacao(pendentes)
        if not aplicar:
            self.stdout.write(
                "SIMULACAO: nenhum backup gravado, nenhum "
                "migrate aplicado.")
            self.stdout.write(
                f"Com --aplicar: backup em {pasta} "
                f"({nome_backup()}), conferencia com "
                "pg_restore --list, confirmacao digitada e "
                "migrate aluno --database=erp.")
            self.stdout.write(
                f'Frase de confirmacao: "{frase}"')
            return

        destino = criar_backup(pasta)
        conferencia = conferir_backup(destino)
        self.stdout.write(f"Backup: {destino}")
        self.stdout.write(
            f"tamanho_bytes: {conferencia['tamanho_bytes']}")
        self.stdout.write(f"sha256: {conferencia['sha256']}")
        self.stdout.write(
            "entradas_no_dump: "
            f"{conferencia['entradas']} (pg_restore --list OK)")
        self.stdout.write(
            "Para aplicar, digite exatamente:")
        self.stdout.write(f'  {frase}')
        try:
            digitado = input("> ")
        except (EOFError, KeyboardInterrupt) as exc:
            raise CommandError(
                "Confirmacao interrompida; nada foi aplicado. "
                f"Backup conferido guardado em {destino}.") from exc
        if digitado != frase:
            raise CommandError(
                "Confirmacao diferente da frase exata; nada foi "
                f"aplicado. Backup conferido guardado em "
                f"{destino}.")
        try:
            aplicar_migrate()
        except Exception as exc:
            raise CommandError(
                "migrate falhou no meio "
                f"({exc.__class__.__name__}). Nao repita por "
                "cima: confira showmigrations --database=erp e "
                f"o backup conferido em {destino} antes de "
                "decidir.") from exc
        depois = coletar_estado()
        self._mostrar_estado("Pos-checagem", depois)
        if depois["cenario"] != "ja_aplicadas" \
                or depois["pendentes"] \
                or depois["tabelas_plataforma_presentes"] \
                != len(TABELAS_PLATAFORMA):
            raise CommandError(
                "Pos-checagem nao fechou em ja_aplicadas "
                f"(cenario {depois['cenario']}, pendentes "
                f"{depois['pendentes']}). Backup conferido em "
                f"{destino}; revise antes de usar o sistema.")
        self.stdout.write(self.style.SUCCESS(
            "Ritual concluido: migrations aplicadas e "
            "pos-checagem em ja_aplicadas. Reinicie o servidor "
            "e faca login de novo."))
