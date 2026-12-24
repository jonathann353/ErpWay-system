"""Leituras ORM de pagamentos."""

from ....models_espelho import PagamentoEspelho
from .base import ALIAS_ERP, _filtrar_tenant, _ler, _normalizar, _valores

def pagamentos_dashboard(fallback_supabase):
    """Todos os pagamentos dos KPIs, recentes primeiro, sem teto."""
    return _ler(
        "pagamentos do dashboard",
        lambda: _normalizar(
            _valores(
                _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
                .order_by("-criado_em", "-id"), PagamentoEspelho,
                ("aluno_id", "valor", "status", "criado_em",
                 "academia_id"))
        ),
        fallback_supabase,
    )


def pagamentos_do_aluno(cod_aluno, fallback_supabase):
    """Pagamentos de um aluno, recentes primeiro."""
    return _ler(
        "pagamentos do aluno",
        lambda: _normalizar(
            _valores(
                _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
                .filter(aluno_id=cod_aluno)
                .order_by("-criado_em", "-id"), PagamentoEspelho)
        ),
        fallback_supabase,
    )


def pagamentos_recentes(limite, fallback_supabase):
    """Pagamentos recentes para relatorio, com o limite pedido."""
    return _ler(
        "pagamentos recentes",
        lambda: _normalizar(
            _valores(
                _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
                .order_by("-criado_em", "-id"),
                PagamentoEspelho)[:limite]
        ),
        fallback_supabase,
    )


def pagamento_por_mp_payment_id(mp_payment_id, fallback_supabase):
    """Um pagamento pelo id do Mercado Pago, ou dict vazio."""
    def consulta():
        linhas = _normalizar(
            _valores(
                _filtrar_tenant(PagamentoEspelho.objects.using(ALIAS_ERP))
                .filter(mp_payment_id=str(mp_payment_id)),
                PagamentoEspelho)[:1]
        )
        return linhas[0] if linhas else {}

    return _ler("pagamento por mp_payment_id", consulta, fallback_supabase)
