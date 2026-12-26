"""Conferencia pos-importacao e desfazer lote sem movimentacao."""

from .base import *  # noqa: F401,F403
from .base import ErroImportacao, alias
from .parse import _data

def conferencia_pos_importacao(academia, lote):
    """Totais de conferencia da virada, derivados do dominio."""
    uso = alias()
    alunos = list(AlunoEspelho.objects.using(uso).filter(
        academia_id=academia.pk).values(
            "cod_aluno", "status", "cod_plano_id"))
    ativos = [a for a in alunos
              if str(a.get("status")).strip().lower()
              in STATUS_ATIVO]
    valores = {
        p["id"]: Decimal(str(p["valor"]))
        for p in PlanoEspelho.objects.using(uso).filter(
            academia_id=academia.pk).annotate(
                valor=Cast("valor_mensal", FloatField())).values(
                    "id", "valor")}
    soma = sum((valores.get(a["cod_plano_id"], Decimal("0"))
                for a in ativos), Decimal("0"))
    hoje = timezone.localdate()
    vencimentos, dividas = 0, Decimal("0")
    # So item criado neste lote conta divida/vencimento:
    # reimportacao de registro existente nao duplica a divida.
    for item in lote.itens.filter(
            acao=ItemImportacao.Acao.CRIADO):
        dados = item.dados_iniciais or {}
        vencimento = dados.get("proximo_vencimento")
        if vencimento:
            data_vencimento = _data(vencimento)
            if isinstance(data_vencimento, date) and \
                    hoje <= data_vencimento <= hoje + timedelta(
                        days=7):
                vencimentos += 1
        dividas += Decimal(str(dados.get("divida_aberta") or "0"))
    return {
        "alunos_ativos": len(ativos),
        "soma_mensalidades": str(soma),
        "vencimentos_7_dias": vencimentos,
        "dividas_abertas": str(dividas),
    }

def _movimentacoes(academia, lote, uso):
    """Contagens de movimentacao propria dos registros criados."""
    itens = list(lote.itens.filter(
        acao=ItemImportacao.Acao.CRIADO))
    alunos = [i.cod_registro for i in itens
              if i.entidade == "aluno"]
    instrutores = [i.cod_registro for i in itens
                   if i.entidade == "instrutor"]
    planos = [i.cod_registro for i in itens
              if i.entidade == "plano"]
    movimentos = {}
    if alunos:
        movimentos["pagamentos"] = PagamentoEspelho.objects.using(
            uso).filter(aluno_id__in=alunos).count()
        movimentos["treinos"] = TreinoEspelho.objects.using(
            uso).filter(cod_aluno_id__in=alunos).count()
        movimentos["avaliacoes"] = AvaliacaoFisicaEspelho.objects \
            .using(uso).filter(cod_aluno_id__in=alunos).count()
        movimentos["alunos_com_login"] = AlunoEspelho.objects \
            .using(uso).filter(
                cod_aluno__in=alunos,
                id_auth__isnull=False).count()
    if instrutores:
        movimentos["treinos_instrutor"] = TreinoEspelho.objects \
            .using(uso).filter(
                cod_instrutor_id__in=instrutores).count()
        movimentos["instrutores_com_login"] = \
            InstrutorEspelho.objects.using(uso).filter(
                cod_instrutor__in=instrutores,
                id_auth__isnull=False).count()
        movimentos["alunos_de_fora_do_lote"] = \
            AlunoEspelho.objects.using(uso).filter(
                cod_instrutor_id__in=instrutores).exclude(
                    cod_aluno__in=alunos).count()
    if planos:
        movimentos["alunos_no_plano_de_fora_do_lote"] = \
            AlunoEspelho.objects.using(uso).filter(
                cod_plano_id__in=planos).exclude(
                    cod_aluno__in=alunos).count()
    movimentos["conferencias_movimentadas"] = \
        ConferenciaCadastro.objects.using(uso).filter(
            academia=academia).exclude(
                estado=ConferenciaCadastro.Estado.PENDENTE).filter(
                    cod_registro__in=alunos + instrutores).count()
    return {k: v for k, v in movimentos.items() if v}

def desfazer_lote(academia, lote, ator, ator_rotulo=""):
    """Desfaz o lote se nada criado tiver movimentacao propria."""
    uso = alias()
    if lote.academia_id != academia.pk:
        raise ErroImportacao("Lote de outra academia.")
    with transaction.atomic(using=uso):
        # H05: trava o lote e confere movimentacao dentro da
        # transacao; desfazer concorrente serializa e o segundo
        # enxerga o lote ja desfeito.
        lote = LoteImportacao.objects.using(uso).select_for_update(
            ).filter(pk=lote.pk, academia=academia).first() or lote
        if lote.status == LoteImportacao.Status.DESFEITO:
            raise ErroImportacao("Este lote ja foi desfeito.")
        movimentos = _movimentacoes(academia, lote, uso)
        if movimentos:
            detalhe = ", ".join(
                f"{nome}: {qtd}"
                for nome, qtd in movimentos.items())
            raise ErroImportacao(
                "Nao da para desfazer: registros do lote ja tem "
                f"movimentacao propria ({detalhe}). Corrija "
                "registro a registro, com auditoria.")
        itens = list(lote.itens.filter(
            acao=ItemImportacao.Acao.CRIADO))
        alunos = [i.cod_registro for i in itens
                  if i.entidade == "aluno"]
        instrutores = [i.cod_registro for i in itens
                       if i.entidade == "instrutor"]
        planos = [i.cod_registro for i in itens
                  if i.entidade == "plano"]
        ConferenciaCadastro.objects.using(uso).filter(
            academia=academia, papel="aluno",
            cod_registro__in=alunos).delete()
        ConferenciaCadastro.objects.using(uso).filter(
            academia=academia, papel="instrutor",
            cod_registro__in=instrutores).delete()
        AlunoEspelho.objects.using(uso).filter(
            cod_aluno__in=alunos,
            academia_id=academia.pk).delete()
        PlanoEspelho.objects.using(uso).filter(
            id__in=planos, academia_id=academia.pk).delete()
        InstrutorEspelho.objects.using(uso).filter(
            cod_instrutor__in=instrutores,
            academia_id=academia.pk).delete()
        lote.status = LoteImportacao.Status.DESFEITO
        lote.desfeito_em = timezone.now()
        lote.desfeito_por = ator
        lote.save(using=uso, update_fields=[
            "status", "desfeito_em", "desfeito_por"])
        AuditoriaPlataforma.objects.using(uso).create(
            academia=academia, ator=ator,
            ator_rotulo=ator_rotulo or getattr(
                ator, "username", "") or "",
            acao="importacao_desfeita", entidade="lote_importacao",
            entidade_id=str(lote.pk),
            detalhes={"removidos": len(itens)})
    return lote
