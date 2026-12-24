"""Vinculo assistido das contas legadas apos backfill (pos-0006).

Depois das migrations 0005-0009 e do backfill, os dados ja sao
da academia, mas as contas antigas nao: o admin legado
(superusuario sem VinculoAcademia) cai no escopo legado nulo e
ve a tela vazia, e aluno/instrutor so entra pelo ID_auth que ja
existia. Este comando fecha essa etapa sem reabrir o B02:

- nada de vinculo automatico por e-mail: o admin e vinculado
  somente quando nomeado explicitamente (--admin-username) para
  uma academia nomeada (--academia-id);
- aluno/instrutor com ID_auth unico na academia sao
  reconhecidos (o vinculo ja existe; nada e gravado neles);
- ID_auth duplicado, sem conta ou apontando para registro de
  outra academia e recusado e listado so por papel+codigo, sem
  dado pessoal, para decisao manual;
- e-mail divergente entre conta e registro e sinalizado, nunca
  corrigido em silencio;
- padrao e dry-run: so relatorio. --aplicar grava em transacao,
  com auditoria, e rodar de novo nao muda nada (idempotente).
"""

import hashlib
import json
from collections import Counter

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from aluno.dominios.contas.autenticacao import eh_dono_plataforma
from aluno.models_espelho import AlunoEspelho, InstrutorEspelho
from aluno.models_plataforma import (
    Academia,
    AuditoriaPlataforma,
    VinculoAcademia,
)


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def _mascarar(username):
    username = str(username or "")
    if len(username) <= 2:
        return username[:1] + "*"
    return username[0] + "***" + username[-1]


def reconhecimento(alias, academia_id):
    """Classifica os ID_auth da academia; leitura pura."""
    contas = {
        u["id"]: u for u in get_user_model().objects.using(alias)
        .values("id", "email", "is_active")}
    registros = []
    for papel, modelo, pk, campo in (
            ("aluno", AlunoEspelho, "cod_aluno", "id_auth"),
            ("instrutor", InstrutorEspelho, "cod_instrutor",
             "id_auth_id")):
        for linha in modelo.objects.using(alias).values(
                pk, "email", "academia_id", campo):
            if linha.get(campo):
                registros.append({
                    "papel": papel, "codigo": linha[pk],
                    "email": linha.get("email"),
                    "academia_id": linha.get("academia_id"),
                    "id_auth": linha[campo]})
    contagem = Counter(r["id_auth"] for r in registros)
    resultado = {
        "reconhecidos": 0, "duplicados": [], "sem_conta": [],
        "email_divergente": 0, "outra_academia": 0,
    }
    for registro in registros:
        if registro["academia_id"] != academia_id:
            if contagem[registro["id_auth"]] > 1:
                resultado["outra_academia"] += 1
            continue
        if contagem[registro["id_auth"]] > 1:
            resultado["duplicados"].append(
                f"{registro['papel']} {registro['codigo']}")
            continue
        conta = contas.get(registro["id_auth"])
        if conta is None:
            resultado["sem_conta"].append(
                f"{registro['papel']} {registro['codigo']}")
            continue
        resultado["reconhecidos"] += 1
        if (conta.get("email") or "").strip().lower() != (
                registro.get("email") or "").strip().lower():
            resultado["email_divergente"] += 1
    return resultado


class Command(BaseCommand):
    help = (
        "Vincula conta admin legada nomeada a uma academia e "
        "reconhece aluno/instrutor ja ligados por ID_auth. "
        "Sem --aplicar e dry-run: so relatorio, nada gravado.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--academia-id", type=int, required=True,
            help="Id da academia destino na area do dono.")
        parser.add_argument(
            "--admin-username", default="",
            help="Username exato da conta admin legada a vincular.")
        parser.add_argument(
            "--confirmo-que-e-admin", action="store_true",
            help="Necessario se a conta tambem e aluno/instrutor "
                 "por ID_auth: confirma que ela e o admin.")
        parser.add_argument(
            "--aplicar", action="store_true",
            help="Grava de verdade. Sem isto, so relatorio.")

    def handle(self, *args, **options):
        alias = _alias()
        academia_id = options["academia_id"]
        academia = (Academia.objects.using(alias)
                    .filter(pk=academia_id).first())
        if academia is None:
            raise CommandError(
                f"Academia {academia_id} nao encontrada. "
                "Nada foi gravado.")

        relatorio = reconhecimento(alias, academia_id)
        self.stdout.write(
            f"academia {academia_id}: aluno/instrutor com ID_auth "
            f"unico reconhecidos: {relatorio['reconhecidos']}")
        self.stdout.write(
            "email divergente (revisar, nao bloqueia o login): "
            f"{relatorio['email_divergente']}")
        for rotulo, chave in (("ID_auth duplicado, recusado",
                               "duplicados"),
                              ("ID_auth sem conta, recusado",
                               "sem_conta")):
            itens = relatorio[chave]
            self.stdout.write(
                f"{rotulo}: {len(itens)}"
                + (f" ({', '.join(itens)})" if itens else ""))

        username = (options["admin_username"] or "").strip()
        if not username:
            self.stdout.write(
                "Sem --admin-username: nenhum admin vinculado. "
                "Nomeie a conta admin legada para vincular.")
            return
        usuario = (get_user_model().objects.using(alias)
                   .filter(username=username).first())
        if usuario is None:
            raise CommandError(
                f"Conta {_mascarar(username)} nao encontrada. "
                "Nada foi gravado.")
        if not usuario.is_active:
            raise CommandError(
                f"Conta {_mascarar(username)} esta desativada. "
                "Nada foi gravado.")
        if eh_dono_plataforma(username):
            raise CommandError(
                "A conta do dono da plataforma nao vira admin de "
                "academia. Nada foi gravado.")
        outro = (VinculoAcademia.objects.using(alias)
                 .filter(usuario=usuario, papel="admin", ativo=True)
                 .exclude(academia_id=academia_id).first())
        if outro is not None:
            raise CommandError(
                f"Conta {_mascarar(username)} ja e admin ativo de "
                f"outra academia ({outro.academia_id}). Recusado; "
                "revogue la antes. Nada foi gravado.")
        eh_registro = (
            AlunoEspelho.objects.using(alias)
            .filter(id_auth=usuario.pk).exists()
            or InstrutorEspelho.objects.using(alias)
            .filter(id_auth_id=usuario.pk).exists())
        if eh_registro and not options["confirmo_que_e_admin"]:
            raise CommandError(
                f"Conta {_mascarar(username)} tambem e aluno/"
                "instrutor por ID_auth. Se ela e mesmo o admin, "
                "repita com --confirmo-que-e-admin. "
                "Nada foi gravado.")
        existente = (VinculoAcademia.objects.using(alias)
                     .filter(usuario=usuario, academia_id=academia_id,
                             papel="admin").first())
        if existente is not None and existente.ativo:
            self.stdout.write(
                f"Conta {_mascarar(username)} ja e admin ativo da "
                f"academia {academia_id}. Nada muda.")
            return
        acao = ("reativar vinculo admin" if existente is not None
                else "criar vinculo admin")
        if not options["aplicar"]:
            self.stdout.write(
                f"Dry-run: {acao} de {_mascarar(username)} na "
                f"academia {academia_id}. Nada foi gravado. "
                "Confira e rode com --aplicar.")
            return
        detalhes = {
            "origem": "vincular_contas_legadas",
            "reconhecidos": relatorio["reconhecidos"],
            "duplicados_recusados": len(relatorio["duplicados"]),
            "sem_conta_recusados": len(relatorio["sem_conta"]),
            "email_divergente": relatorio["email_divergente"],
        }
        detalhes["impressao"] = hashlib.sha256(json.dumps(
            [academia_id, usuario.pk, detalhes],
            sort_keys=True).encode()).hexdigest()
        with transaction.atomic(using=alias):
            if existente is not None:
                existente.ativo = True
                existente.save(using=alias, update_fields=[
                    "ativo", "atualizado_em"])
            else:
                VinculoAcademia.objects.using(alias).create(
                    academia_id=academia_id, usuario=usuario,
                    papel="admin", ativo=True)
            ja_auditado = (
                AuditoriaPlataforma.objects.using(alias)
                .filter(acao="vinculo_legado_admin",
                        academia_id=academia_id,
                        entidade_id=str(usuario.pk))
                .filter(detalhes__impressao=detalhes["impressao"])
                .exists())
            if not ja_auditado:
                AuditoriaPlataforma.objects.using(alias).create(
                    academia_id=academia_id, ator=None,
                    ator_rotulo="comando vincular_contas_legadas",
                    acao="vinculo_legado_admin", entidade="usuario",
                    entidade_id=str(usuario.pk), detalhes=detalhes)
        self.stdout.write(self.style.SUCCESS(
            f"Vinculo aplicado: {_mascarar(username)} agora e "
            f"admin da academia {academia_id}. Saia e entre de "
            "novo para a sessao nascer com a academia. Rodar de "
            "novo nao muda nada."))
