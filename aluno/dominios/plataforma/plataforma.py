"""Fundacao da plataforma multi-tenant (Fase 1, pacote 1).

Este modulo e a especificacao executavel das decisoes ja tomadas,
sem tocar no banco atual nem nas tres telas: nenhum model/migration
nasce antes do DDL real do Supabase (ver docs/fase1/). Quando os
models chegarem, estas constantes e regras viram a fonte unica dos
padroes por academia, em vez de texto solto espalhado pelas views.

Regras registradas:
- Um sistema so, sem fork por cliente: variacao e configuracao e
  feature flag por academia.
- Cadastro por convite; o dono da plataforma cadastra a academia,
  ativa os modulos e o responsavel pelo contrato recebe o convite.
- Varias assinaturas por aluno no modelo, uma principal mais
  adicionais na operacao, cobranca consolidada quando os ciclos
  coincidirem.
- Metodos de pagamento por etapas, atras de flag: so o Pix manual
  (que ja funciona) nasce ligado.
"""

# Cinco papeis modelados; tres ativos na operacao de hoje. Owner e
# recepcao ganham tela e matriz de permissao depois, sem refazer o
# banco. O dono da plataforma nao e um papel de academia: e um nivel
# acima, com conta separada.
PAPEIS = ("owner", "admin", "recepcao", "instrutor", "aluno")
PAPEIS_ATIVOS = ("admin", "instrutor", "aluno")

# Modulos/metodos ligaveis por academia. Padrao conservador: so o
# que ja esta provado em uso nasce ligado.
MODULOS_PADRAO = {
    "pix_manual": True,
    "pix_automatico": False,
    "cartao_recorrente": False,
    "boleto_hibrido": False,
    "cartao_parcelado": False,
    "baixa_manual": False,
    "regua_cobranca": False,
    "aulas_experimentais": True,
    "notificacoes": True,
    "relatorios_pdf": True,
}

# B04: so estes modulos tem operacao real no codigo hoje. Ligar
# flag de metodo ainda nao implementado nao finge funcionar: a
# area do dono recusa a ativacao com aviso honesto.
MODULOS_IMPLEMENTADOS = frozenset({
    "pix_manual", "aulas_experimentais", "notificacoes",
    "relatorios_pdf",
})

# Limite de alunos ativos por plano SaaS.
LIMITES_ALUNOS_ATIVOS_PLANO = {
    "Essencial": 100,
    "Profissional": 300,
    "Premium": 700,
}

# Tabela comercial fechada por Jonathan em 2026-12-27 apos estudo
# de mercado. E o padrao de venda: o dono pode ajustar o valor de
# uma academia especifica na assinatura dela, sem mudar a tabela.
PRECOS_PLANO_SAAS = {
    "Essencial": {"mensalidade": "149.00", "implantacao": "499.00"},
    "Profissional": {"mensalidade": "249.00", "implantacao": "799.00"},
    "Premium": {"mensalidade": "449.00", "implantacao": "1199.00"},
}

# Atraso da mensalidade do sistema: carencia antes de a academia
# entrar em somente leitura (mesma regra do trial vencido).
CARENCIA_COBRANCA_SAAS_DIAS = 7


def precos_plano_saas(plano_saas):
    """(mensalidade, implantacao) Decimal do plano, ou (None, None)."""
    from decimal import Decimal

    precos = PRECOS_PLANO_SAAS.get(
        (plano_saas or "").strip().title())
    if not precos:
        return None, None
    return (Decimal(precos["mensalidade"]),
            Decimal(precos["implantacao"]))


def modulo_implementado(nome):
    return nome in MODULOS_IMPLEMENTADOS


def limite_alunos_ativos(plano_saas):
    """Limite do plano, ou None sem plano conhecido (sem travar)."""
    return LIMITES_ALUNOS_ATIVOS_PLANO.get(
        (plano_saas or "").strip().title())


# Politicas padrao de uma academia nova; cada academia ajusta as
# suas na area do dono ou na propria administracao, sem codigo novo.
CONFIG_PADRAO_ACADEMIA = {
    # 'aniversario_matricula' ou 'dia_fixo' (+ vencimento_dia_fixo)
    "vencimento": "aniversario_matricula",
    "vencimento_dia_fixo": None,
    # 'principal_e_adicionais' ou 'assinatura_unica'
    "assinaturas": "principal_e_adicionais",
    # 'consolidada' ou 'separada'
    "cobranca": "consolidada",
    "cadastro": "convite",
    "matricula_cobrada": False,
    "tolerancia_atraso_dias": 5,
    "bloqueio_acesso_dias": None,
}


class AcademiaDivergente(PermissionError):
    """Registro de outra academia: tratar como inexistente (404)."""


def configuracao_academia(sobreposicoes=None):
    """Configuracao efetiva: padrao da plataforma + ajustes da academia."""
    config = dict(CONFIG_PADRAO_ACADEMIA)
    for chave, valor in (sobreposicoes or {}).items():
        if chave in config:
            config[chave] = valor
    return config


def modulos_academia(sobreposicoes=None):
    """Flags efetivas: padrao desligado, salvo o ja provado em uso."""
    modulos = dict(MODULOS_PADRAO)
    for chave, valor in (sobreposicoes or {}).items():
        if chave in modulos:
            modulos[chave] = bool(valor)
    return modulos


def modulo_ativo(modulos, nome):
    return bool((modulos or {}).get(nome, False))


def exigir_mesma_academia(academia_id, registro):
    """Barreira de isolamento entre academias.

    Enquanto nao ha coluna academia_id no banco, esta funcao e a
    especificacao testada da regra; com o DDL real, o filtro passa a
    ser feito na consulta (e provado por teste de integracao), e
    esta checagem fica como segunda barreira na borda.
    """
    if registro is None:
        raise AcademiaDivergente("registro inexistente")
    dono = registro.get("academia_id") if isinstance(registro, dict) \
        else getattr(registro, "academia_id", None)
    if academia_id is None or dono != academia_id:
        raise AcademiaDivergente("registro de outra academia")
    return registro


def filtrar_da_academia(academia_id, registros):
    return [r for r in registros
            if (r.get("academia_id") if isinstance(r, dict)
                else getattr(r, "academia_id", None)) == academia_id]
