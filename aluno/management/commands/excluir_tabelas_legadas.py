"""Exclui as tabelas legadas sem uso no codigo atual.

Tabelas: ``administrativo``, ``agendamentos``, ``bloqueios_horario``,
``agendamento_log`` e ``messages`` (esta ultima e a tabela antiga de
mensagens entre aluno/instrutor; nao tem relacao com o framework de
mensagens do Django, que guarda na sessao/cookie e nao usa tabela).

Prova de desuso (2026-12-24, main 8ec361f): busca no repositorio
inteiro encontrou esses nomes apenas em documentacao historica
(docs/fase1/), na lista do comando ``zerar_banco_teste`` e em usos do
framework ``django.contrib.messages``. Nenhum modelo, ``db_table``,
consulta ORM, chamada Supabase ``.table(...)``, SQL cru, template ou
rota le ou escreve nessas tabelas. As rotas da agenda antiga foram
removidas na Fase 0 e as tabelas preservadas de proposito ate aqui.

Uso seguro, nesta ordem:

1. Backup conferido fora do banco (o comando nao faz backup).
2. Simulacao (padrao, nao exclui nada)::

       python manage.py excluir_tabelas_legadas

3. Aplicacao, so com backup conferido e a frase exata::

       python manage.py excluir_tabelas_legadas --aplicar \\
           --backup-conferido --confirmo "EXCLUIR TABELAS LEGADAS"

Travas: recusa fora de ambiente de teste (``DJANGO_DEBUG=True`` ou
``ERP_AMBIENTE_TESTE=1``), recusa sem a frase exata, recusa sem
``--backup-conferido``, recusa se alguma tabela fora da lista tiver
chave estrangeira ou view apontando para uma legada, e roda numa
transacao unica sem CASCADE: dependencia inesperada faz tudo falhar
sem excluir nada. Tabela legada ja ausente e apenas listada.
"""

import os
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

FRASE_CONFIRMACAO = "EXCLUIR TABELAS LEGADAS"

# Ordem: filhas provaveis antes das maes entre as proprias legadas.
TABELAS_LEGADAS = (
    "agendamento_log",
    "agendamentos",
    "bloqueios_horario",
    "administrativo",
    "messages",
)


def _mascarar(valor):
    texto = str(valor or "")
    if len(texto) <= 4:
        return "***"
    return f"{texto[:2]}***{texto[-2:]}"


class Command(BaseCommand):
    help = (
        "Exclui as tabelas legadas sem uso (administrativo, "
        "agendamentos, bloqueios_horario, agendamento_log, "
        "messages). Padrao: simulacao."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--database", default="erp",
            help="Alias do banco (padrao: erp).",
        )
        parser.add_argument(
            "--aplicar", action="store_true",
            help="Exclui de verdade. Sem isto, so simula e conta.",
        )
        parser.add_argument(
            "--backup-conferido", action="store_true",
            help="Declara que o backup foi feito e conferido fora do banco.",
        )
        parser.add_argument(
            "--confirmo", default="",
            help=f'Frase exata obrigatoria para aplicar: "{FRASE_CONFIRMACAO}".',
        )

    def _ambiente_teste(self):
        return bool(settings.DEBUG) or os.environ.get(
            "ERP_AMBIENTE_TESTE", "") == "1"

    def _contagens(self, conexao, tabelas):
        contagens = {}
        with conexao.cursor() as cursor:
            for tabela in tabelas:
                cursor.execute(f'SELECT COUNT(*) FROM "{tabela}"')
                contagens[tabela] = cursor.fetchone()[0]
        return contagens

    def _dependencias_externas(self, conexao, presentes):
        """FKs e views de fora da lista apontando para uma legada."""
        legadas = set(TABELAS_LEGADAS)
        dependencias = []
        with conexao.cursor() as cursor:
            if conexao.vendor == "postgresql":
                marcas = ", ".join(["%s"] * len(presentes))
                cursor.execute(
                    "SELECT DISTINCT origem.relname, destino.relname "
                    "FROM pg_constraint c "
                    "JOIN pg_class origem ON origem.oid = c.conrelid "
                    "JOIN pg_class destino ON destino.oid = c.confrelid "
                    "WHERE c.contype = 'f' "
                    f"AND destino.relname IN ({marcas})",
                    presentes)
                for origem, destino in cursor.fetchall():
                    if origem not in legadas:
                        dependencias.append(
                            f"chave estrangeira de {origem} para {destino}")
                cursor.execute(
                    "SELECT view_name, table_name "
                    "FROM information_schema.view_table_usage "
                    f"WHERE table_name IN ({marcas})",
                    presentes)
                for view, tabela in cursor.fetchall():
                    dependencias.append(
                        f"view {view} usa {tabela}")
            else:
                tabelas = conexao.introspection.table_names()
                for tabela in tabelas:
                    if tabela in legadas:
                        continue
                    cursor.execute(
                        f'PRAGMA foreign_key_list("{tabela}")')
                    for linha in cursor.fetchall():
                        # linha[2] e a tabela referenciada
                        if linha[2] in legadas:
                            dependencias.append(
                                f"chave estrangeira de {tabela} "
                                f"para {linha[2]}")
                cursor.execute(
                    "SELECT name, sql FROM sqlite_master "
                    "WHERE type = 'view'")
                for view, sql in cursor.fetchall():
                    for legada in presentes:
                        if re.search(rf"\b{re.escape(legada)}\b",
                                     sql or ""):
                            dependencias.append(
                                f"view {view} usa {legada}")
        return sorted(set(dependencias))

    def handle(self, *args, **options):
        alias = options["database"]
        if alias not in connections:
            raise CommandError(
                f"Alias '{alias}' nao configurado. Confira as "
                "variaveis ERP_DB_* no .env; nada foi excluido.")
        if not self._ambiente_teste():
            raise CommandError(
                "Recusado: ambiente nao e de teste (DJANGO_DEBUG "
                "desligado e ERP_AMBIENTE_TESTE diferente de 1). "
                "Nada foi excluido.")

        conexao = connections[alias]
        config = conexao.settings_dict
        self.stdout.write(
            f"Banco: alias={alias} motor={conexao.vendor} "
            f"nome={_mascarar(config.get('NAME'))} "
            f"host={_mascarar(config.get('HOST'))}")

        existentes = set(conexao.introspection.table_names())
        presentes = [t for t in TABELAS_LEGADAS if t in existentes]
        ausentes = [t for t in TABELAS_LEGADAS if t not in existentes]

        if presentes:
            contagens = self._contagens(conexao, presentes)
            for tabela in presentes:
                self.stdout.write(
                    f"  {tabela}: {contagens[tabela]} registro(s)")
        if ausentes:
            self.stdout.write(
                "Tabelas legadas ja ausentes (ignoradas): "
                + ", ".join(ausentes))

        dependencias = (
            self._dependencias_externas(conexao, presentes)
            if presentes else [])
        if dependencias:
            for dependencia in dependencias:
                self.stdout.write(self.style.WARNING(
                    "Dependencia externa: " + dependencia))

        if not options["aplicar"]:
            self.stdout.write(self.style.WARNING(
                "Simulacao: nada foi excluido. Para aplicar, faca o "
                "backup conferido e rode com --aplicar "
                "--backup-conferido --confirmo "
                f'"{FRASE_CONFIRMACAO}".'))
            return

        if not presentes:
            self.stdout.write(self.style.SUCCESS(
                "Nenhuma tabela legada presente: nada a excluir."))
            return
        if dependencias:
            raise CommandError(
                "Recusado: dependencia externa apontando para "
                "tabela legada (" + "; ".join(dependencias) + "). "
                "Nada foi excluido; confira a dependencia antes.")
        if not options["backup_conferido"]:
            raise CommandError(
                "Recusado: falta --backup-conferido. Faca o backup, "
                "confira o arquivo fora do banco e so entao aplique. "
                "Nada foi excluido.")
        if options["confirmo"] != FRASE_CONFIRMACAO:
            raise CommandError(
                "Recusado: frase de confirmacao ausente ou diferente "
                f'de "{FRASE_CONFIRMACAO}". Nada foi excluido.')

        with transaction.atomic(using=alias):
            with conexao.cursor() as cursor:
                for tabela in presentes:
                    # Sem CASCADE de proposito: dependencia nao
                    # prevista faz a transacao inteira falhar.
                    cursor.execute(f'DROP TABLE "{tabela}"')

        restantes = [
            t for t in presentes
            if t in set(conexao.introspection.table_names())]
        if restantes:
            raise CommandError(
                "Atencao: tabelas legadas ainda presentes: "
                + ", ".join(restantes) + ". Confira antes de seguir.")
        self.stdout.write(self.style.SUCCESS(
            "Tabelas legadas excluidas: " + ", ".join(presentes)
            + ". Estrutura do sistema e migrations intactas."))
        self.stdout.write(
            "Confira com `python manage.py zerar_banco_teste`: as "
            "legadas aparecem como ausentes ignoradas, o que e o "
            "esperado daqui em diante.")
