"""Diagnostico somente leitura de vinculos legados (B02).

Contagens para revisar contas orfas do cadastro publico antigo e
vinculos suspeitos, sem mostrar dado pessoal e sem gravar nada:
nada e apagado nem vinculado automaticamente. A decisao sobre
cada conta e manual, conferindo com a pessoa.
"""

from collections import Counter

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.utils import timezone

from aluno.dominios.contas import convites
from aluno.models_espelho import AlunoEspelho, InstrutorEspelho
from aluno.models_plataforma import (
    ConvitePrimeiroAcesso,
    VinculoAcademia,
)


def _ativo_aluno(status):
    return str(status or "").strip().lower() in (
        "true", "t", "1", "ativo", "ativa", "sim", "s", "on")


def coletar(alias):
    """Contagens do diagnostico; leitura pura, sem dado pessoal."""
    usuarios = list(get_user_model().objects.using(alias).values(
        "id", "email", "is_active", "is_staff", "is_superuser"))
    por_id = {u["id"]: u for u in usuarios}
    alunos = list(AlunoEspelho.objects.using(alias).values(
        "cod_aluno", "email", "status", "id_auth"))
    instrutores = list(InstrutorEspelho.objects.using(alias).values(
        "cod_instrutor", "email", "status", "id_auth_id"))

    vinculados = set()
    duplicados = 0
    inexistentes = 0
    email_divergente = 0
    for registro, campo in (
            [(a, "id_auth") for a in alunos]
            + [(i, "id_auth_id") for i in instrutores]):
        id_auth = registro.get(campo)
        if not id_auth:
            continue
        vinculados.add(id_auth)
        conta = por_id.get(id_auth)
        if conta is None:
            inexistentes += 1
        elif (conta.get("email") or "").strip().lower() != (
                registro.get("email") or "").strip().lower():
            email_divergente += 1
    contagem = Counter(
        [a["id_auth"] for a in alunos if a.get("id_auth")]
        + [i["id_auth_id"] for i in instrutores
           if i.get("id_auth_id")])
    duplicados = sum(1 for total in contagem.values() if total > 1)

    try:
        vinculados |= set(VinculoAcademia.objects.using(alias)
                          .values_list("usuario_id", flat=True))
        vinculo_academia = "disponivel"
    except DatabaseError:
        vinculo_academia = "indisponivel"

    orfas = [
        u for u in usuarios
        if u["is_active"] and not u["is_staff"]
        and not u["is_superuser"] and u["id"] not in vinculados
    ]

    resultado = {
        "contas_total": len(usuarios),
        "contas_ativas_sem_vinculo": len(orfas),
        "alunos_ativos_sem_login": sum(
            1 for a in alunos
            if _ativo_aluno(a.get("status")) and not a.get("id_auth")),
        "instrutores_ativos_sem_login": sum(
            1 for i in instrutores
            if i.get("status") is True and not i.get("id_auth_id")),
        "id_auth_sem_conta": inexistentes,
        "id_auth_duplicado": duplicados,
        "vinculo_email_divergente": email_divergente,
        "vinculo_academia": vinculo_academia,
    }
    if convites.primeiro_acesso_disponivel():
        agora = timezone.now()
        pendentes = ConvitePrimeiroAcesso.objects.using(alias).filter(
            status=ConvitePrimeiroAcesso.Status.PENDENTE)
        resultado["convites_pendentes"] = pendentes.filter(
            expira_em__gt=agora).count()
        resultado["convites_pendentes_expirados"] = pendentes.filter(
            expira_em__lte=agora).count()
    else:
        resultado["convites_pendentes"] = "indisponivel (0005)"
        resultado["convites_pendentes_expirados"] = "indisponivel (0005)"
    return resultado


class Command(BaseCommand):
    help = (
        "Diagnostico somente leitura de vinculos legados (B02): "
        "contagens de contas orfas e vinculos suspeitos, sem dado "
        "pessoal e sem gravar nada."
    )

    def handle(self, *args, **options):
        if "erp" not in settings.DATABASES:
            raise CommandError(
                "Alias erp nao configurado: preencha ERP_DB_HOST, "
                "ERP_DB_NAME, ERP_DB_USER e ERP_DB_PASSWORD no .env "
                "local. Nada foi lido nem gravado.")
        try:
            resultado = coletar("erp")
        except DatabaseError as exc:
            raise CommandError(
                "Falha no diagnostico somente leitura "
                f"({exc.__class__.__name__}). Nada foi gravado."
            ) from exc
        self.stdout.write("Diagnostico de vinculos legados (B02)")
        for chave, valor in resultado.items():
            self.stdout.write(f"{chave}: {valor}")
        self.stdout.write(
            "Nada foi apagado nem vinculado. Revisao manual, "
            "conferindo com a pessoa, antes de qualquer decisao.")
