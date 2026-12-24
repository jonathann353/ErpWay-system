"""Zera os dados do banco de teste, inclusive a conta do dono.

Uso seguro, nesta ordem:

1. Backup conferido fora do banco (o comando nao faz backup).
2. Simulacao (padrao, nao apaga nada)::

       python manage.py zerar_banco_teste

3. Aplicacao, so com backup conferido e a frase exata::

       python manage.py zerar_banco_teste --aplicar --backup-conferido \\
           --confirmo "ZERAR TUDO INCLUSIVE DONO"

O que zera: dominio (aluno, instrutor, treino...), plataforma
(academias, convites, vinculos, auditoria, 2FA do dono...), contas
(auth_user e ligacoes), sessoes, log do admin e tabelas legadas
conhecidas. O que fica: a estrutura das tabelas, ``django_migrations``
(as migrations continuam aplicadas), ``django_content_type`` e
``auth_permission``. Nenhuma tabela e dropada e nenhuma tabela
desconhecida e tocada: ela e apenas listada na simulacao.

Travas: recusa fora de ambiente de teste (``DJANGO_DEBUG=True`` ou
``ERP_AMBIENTE_TESTE=1``), recusa sem a frase exata, recusa sem
``--backup-conferido`` e roda numa transacao unica: se algo falhar
no meio, nada e apagado. Contagens sao mostradas sem dado pessoal e
o banco e identificado de forma mascarada.
"""

import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

FRASE_CONFIRMACAO = "ZERAR TUDO INCLUSIVE DONO"

# Ordem: filhas antes das maes, para o TRUNCATE/DELETE nao esbarrar
# em chave estrangeira entre as tabelas listadas. Sem CASCADE de
# proposito: tabela desconhecida apontando para uma destas faz a
# transacao falhar e nada e apagado, em vez de apagar a desconhecida
# em silencio.
TABELAS_ZERAR = (
    # Plataforma (filhas primeiro)
    "plataforma_item_importacao",
    "plataforma_lote_importacao",
    "plataforma_conferencia_cadastro",
    "plataforma_consentimento_titular",
    "plataforma_solicitacao_titular",
    "plataforma_convite_primeiro_acesso",
    "plataforma_convite_academia",
    "plataforma_vinculo_academia",
    "plataforma_modulo_academia",
    "plataforma_configuracao_academia",
    "plataforma_dois_fatores_dono",
    "plataforma_auditoria",
    "plataforma_academia",
    # Dominio
    "notificacoes",
    "pagamentos",
    "exercicio",
    "treino",
    "avaliacao_fisica",
    "aulas_experimentais",
    "aluno",
    "instrutor",
    "planos",
    "aluno_aula",
    "aluno_produtoadmin",
    # Legadas conhecidas (DDL real de 2026-12-22)
    "agendamento_log",
    "agendamentos",
    "bloqueios_horario",
    "administrativo",
    "messages",
    # Contas e sessao (inclusive o dono da plataforma)
    "auth_user_groups",
    "auth_user_user_permissions",
    "auth_group_permissions",
    "auth_group",
    "django_admin_log",
    "django_session",
    "auth_user",
)

# Nunca tocadas: estrutura de migrations e catalogo do Django.
TABELAS_PRESERVADAS = (
    "django_migrations",
    "django_content_type",
    "auth_permission",
)


def _mascarar(valor):
    texto = str(valor or "")
    if len(texto) <= 4:
        return "***"
    return f"{texto[:2]}***{texto[-2:]}"


class Command(BaseCommand):
    help = (
        "Zera os dados do banco de teste (inclusive o dono), "
        "preservando estrutura e migrations. Padrao: simulacao."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--database", default="erp",
            help="Alias do banco (padrao: erp).",
        )
        parser.add_argument(
            "--aplicar", action="store_true",
            help="Apaga de verdade. Sem isto, so simula e conta.",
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
                cursor.execute(
                    f'SELECT COUNT(*) FROM "{tabela}"')
                contagens[tabela] = cursor.fetchone()[0]
        return contagens

    def handle(self, *args, **options):
        alias = options["database"]
        if alias not in connections:
            raise CommandError(
                f"Alias '{alias}' nao configurado. Confira as "
                "variaveis ERP_DB_* no .env; nada foi apagado.")
        if not self._ambiente_teste():
            raise CommandError(
                "Recusado: ambiente nao e de teste (DJANGO_DEBUG "
                "desligado e ERP_AMBIENTE_TESTE diferente de 1). "
                "Nada foi apagado.")

        conexao = connections[alias]
        config = conexao.settings_dict
        self.stdout.write(
            f"Banco: alias={alias} motor={conexao.vendor} "
            f"nome={_mascarar(config.get('NAME'))} "
            f"host={_mascarar(config.get('HOST'))}")

        existentes = set(conexao.introspection.table_names())
        presentes = [t for t in TABELAS_ZERAR if t in existentes]
        ausentes = [t for t in TABELAS_ZERAR if t not in existentes]
        desconhecidas = sorted(
            existentes - set(TABELAS_ZERAR) - set(TABELAS_PRESERVADAS))

        antes = self._contagens(conexao, presentes)
        total = sum(antes.values())
        for tabela in presentes:
            self.stdout.write(f"  {tabela}: {antes[tabela]} registro(s)")
        if ausentes:
            self.stdout.write(
                "Tabelas conhecidas ausentes (ignoradas): "
                + ", ".join(ausentes))
        if desconhecidas:
            self.stdout.write(self.style.WARNING(
                "Tabelas desconhecidas NAO tocadas: "
                + ", ".join(desconhecidas)))
        self.stdout.write(
            "Preservadas: " + ", ".join(TABELAS_PRESERVADAS))
        self.stdout.write(f"Total a zerar: {total} registro(s).")

        if not options["aplicar"]:
            self.stdout.write(self.style.WARNING(
                "Simulacao: nada foi apagado. Para aplicar, faca o "
                "backup conferido e rode com --aplicar "
                "--backup-conferido --confirmo "
                f'"{FRASE_CONFIRMACAO}".'))
            return

        if not options["backup_conferido"]:
            raise CommandError(
                "Recusado: falta --backup-conferido. Faca o backup, "
                "confira o arquivo fora do banco e so entao aplique. "
                "Nada foi apagado.")
        if options["confirmo"] != FRASE_CONFIRMACAO:
            raise CommandError(
                "Recusado: frase de confirmacao ausente ou diferente "
                f'de "{FRASE_CONFIRMACAO}". Nada foi apagado.')

        with transaction.atomic(using=alias):
            with conexao.cursor() as cursor:
                if conexao.vendor == "postgresql":
                    lista = ", ".join(f'"{t}"' for t in presentes)
                    cursor.execute(
                        f"TRUNCATE TABLE {lista} RESTART IDENTITY")
                else:
                    for tabela in presentes:
                        cursor.execute(f'DELETE FROM "{tabela}"')
                    if "sqlite_sequence" in existentes:
                        marcas = ", ".join(["%s"] * len(presentes))
                        cursor.execute(
                            "DELETE FROM sqlite_sequence "
                            f"WHERE name IN ({marcas})", presentes)

        depois = self._contagens(conexao, presentes)
        restantes = {t: n for t, n in depois.items() if n}
        if restantes:
            raise CommandError(
                f"Atencao: restaram registros em {restantes}. "
                "Confira antes de seguir.")
        self.stdout.write(self.style.SUCCESS(
            "Banco de teste zerado: todas as tabelas listadas com "
            "0 registro(s), estrutura e migrations intactas."))
        self.stdout.write(
            "Proximo passo: recriar o dono com "
            "`python manage.py criar_dono_plataforma`, conferir o "
            "username em ERP_PLATFORM_OWNER_USERNAMES no .env e "
            "ativar o 2FA em /dono/dois-fatores/. Roteiro completo "
            "em docs/teste-do-zero.md.")
