"""Exclui as tabelas legadas sem uso no codigo atual.

Tabelas: ``administrativo``, ``agendamentos``, ``bloqueios_horario``,
``agendamento_log`` e ``messages`` (esta ultima e a tabela antiga de
mensagens entre aluno/instrutor; nao tem relacao com o framework de
mensagens do Django, que guarda na sessao/cookie e nao usa tabela),
mais a cadeia de views legadas encontrada pela trava de
dependencia nas simulacoes reais de 2026-12-24:
``vw_agendamentos_mobile`` e ``vw_calendario_agendamentos`` leem
``vw_agendamentos_completo``, que le ``agendamentos``.

Prova de desuso (2026-12-24, main 8ec361f): busca no repositorio
inteiro encontrou esses nomes apenas em documentacao historica
(docs/fase1/), na lista do comando ``zerar_banco_teste`` e em usos do
framework ``django.contrib.messages``. Nenhum modelo, ``db_table``,
consulta ORM, chamada Supabase ``.table(...)``, SQL cru, template ou
rota le ou escreve nessas tabelas. Busca pelos nomes das tres
views no repositorio inteiro tambem nao encontrou nenhum uso
(``vw_agendamentos_mobile`` e ``vw_calendario_agendamentos`` com
zero ocorrencias fora deste comando e dos testes dele). As rotas da
agenda antiga foram removidas na Fase 0 e as tabelas preservadas de
proposito ate aqui.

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
chave estrangeira ou view fora da lista apontando para uma legada ou
para uma view conhecida, e roda numa transacao unica sem CASCADE,
excluindo as views dependentes antes da view que leem e todas antes
das tabelas: dependencia inesperada faz tudo
falhar sem excluir nada. Tabela ou view legada ja ausente e apenas
listada.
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

# Views legadas conhecidas, em ordem de exclusao: as dependentes
# (mobile/calendario) antes da view que leem (completo), e todas
# antes das tabelas.
VIEWS_LEGADAS = (
    "vw_agendamentos_mobile",
    "vw_calendario_agendamentos",
    "vw_agendamentos_completo",
)


def _mascarar(valor):
    texto = str(valor or "")
    if len(texto) <= 4:
        return "***"
    return f"{texto[:2]}***{texto[-2:]}"


class Command(BaseCommand):
    help = (
        "Exclui as tabelas e views legadas sem uso "
        "(administrativo, agendamentos, bloqueios_horario, "
        "agendamento_log, messages, vw_agendamentos_mobile, "
        "vw_calendario_agendamentos, vw_agendamentos_completo). "
        "Padrao: simulacao."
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

    def _views_existentes(self, conexao):
        """Views conhecidas presentes, com o tipo de cada uma."""
        encontradas = {}
        with conexao.cursor() as cursor:
            if conexao.vendor == "postgresql":
                marcas = ", ".join(["%s"] * len(VIEWS_LEGADAS))
                cursor.execute(
                    "SELECT relname, relkind FROM pg_class "
                    "WHERE relkind IN ('v', 'm') "
                    f"AND relname IN ({marcas})",
                    list(VIEWS_LEGADAS))
                for nome, tipo in cursor.fetchall():
                    encontradas[nome] = (
                        "materializada" if tipo == "m" else "view")
            else:
                marcas = ", ".join(["%s"] * len(VIEWS_LEGADAS))
                cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'view' "
                    f"AND name IN ({marcas})",
                    list(VIEWS_LEGADAS))
                for (nome,) in cursor.fetchall():
                    encontradas[nome] = "view"
        return encontradas

    def _dependencias_externas(self, conexao, presentes,
                               views_presentes=()):
        """FKs e views de fora da lista apontando para uma legada.

        View conhecida usando tabela legada ou outra view conhecida
        nao e dependencia externa, pois a cadeia inteira entra na
        exclusao; qualquer outro objeto usando uma delas bloqueia.
        """
        legadas = set(TABELAS_LEGADAS)
        conhecidas = set(VIEWS_LEGADAS)
        alvos = list(presentes) + list(views_presentes)
        dependencias = []
        with conexao.cursor() as cursor:
            if conexao.vendor == "postgresql":
                if presentes:
                    marcas = ", ".join(["%s"] * len(presentes))
                    cursor.execute(
                        "SELECT DISTINCT origem.relname, "
                        "destino.relname "
                        "FROM pg_constraint c "
                        "JOIN pg_class origem "
                        "ON origem.oid = c.conrelid "
                        "JOIN pg_class destino "
                        "ON destino.oid = c.confrelid "
                        "WHERE c.contype = 'f' "
                        f"AND destino.relname IN ({marcas})",
                        presentes)
                    for origem, destino in cursor.fetchall():
                        if origem not in legadas:
                            dependencias.append(
                                "chave estrangeira de "
                                f"{origem} para {destino}")
                marcas_alvos = ", ".join(["%s"] * len(alvos))
                cursor.execute(
                    "SELECT view_name, table_name "
                    "FROM information_schema.view_table_usage "
                    f"WHERE table_name IN ({marcas_alvos})",
                    alvos)
                for view, tabela in cursor.fetchall():
                    if view in conhecidas and (tabela in legadas or tabela in conhecidas):
                        continue
                    dependencias.append(
                        f"view {view} usa {tabela}")
            else:
                tabelas = conexao.introspection.table_names()
                for tabela in tabelas:
                    if tabela in legadas or tabela in conhecidas:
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
                    for alvo in alvos:
                        if view in conhecidas and (alvo in legadas or alvo in conhecidas):
                            continue
                        if re.search(rf"\b{re.escape(alvo)}\b",
                                     sql or ""):
                            dependencias.append(
                                f"view {view} usa {alvo}")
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

        views = self._views_existentes(conexao)
        views_presentes = [v for v in VIEWS_LEGADAS if v in views]
        views_ausentes = [v for v in VIEWS_LEGADAS if v not in views]
        for view in views_presentes:
            self.stdout.write(
                f"  {view}: {views[view]} legada conhecida, "
                "excluida antes das tabelas")
        if views_ausentes:
            self.stdout.write(
                "Views legadas ja ausentes (ignoradas): "
                + ", ".join(views_ausentes))

        dependencias = (
            self._dependencias_externas(
                conexao, presentes, views_presentes)
            if presentes or views_presentes else [])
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

        if not presentes and not views_presentes:
            self.stdout.write(self.style.SUCCESS(
                "Nenhuma tabela ou view legada presente: "
                "nada a excluir."))
            return
        if dependencias:
            raise CommandError(
                "Recusado: dependencia externa apontando para "
                "tabela ou view legada (" + "; ".join(dependencias)
                + "). "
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
                for view in views_presentes:
                    # Views em ordem de dependencia (dependentes
                    # primeiro) e antes das tabelas, sem CASCADE:
                    # objeto dependente nao previsto faz tudo falhar.
                    if views[view] == "materializada":
                        cursor.execute(
                            f'DROP MATERIALIZED VIEW "{view}"')
                    else:
                        cursor.execute(f'DROP VIEW "{view}"')
                for tabela in presentes:
                    # Sem CASCADE de proposito: dependencia nao
                    # prevista faz a transacao inteira falhar.
                    cursor.execute(f'DROP TABLE "{tabela}"')

        restantes = [
            t for t in presentes
            if t in set(conexao.introspection.table_names())]
        restantes += [
            v for v in views_presentes
            if v in self._views_existentes(conexao)]
        if restantes:
            raise CommandError(
                "Atencao: tabelas ou views legadas ainda presentes: "
                + ", ".join(restantes) + ". Confira antes de seguir.")
        excluidas = views_presentes + presentes
        self.stdout.write(self.style.SUCCESS(
            "Tabelas e views legadas excluidas: "
            + ", ".join(excluidas)
            + ". Estrutura do sistema e migrations intactas."))
        self.stdout.write(
            "Confira com `python manage.py zerar_banco_teste`: as "
            "legadas aparecem como ausentes ignoradas, o que e o "
            "esperado daqui em diante.")
