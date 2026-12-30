"""Escritas ORM da academia: plano, agenda, aluno e instrutor."""

from .base import *  # noqa: F401,F403
from .base import _escrever, _carimbar, _exigir_tenant, _decimal, _texto, _opcional, _inteiro, coluna_sobrenome_instrutor_existe, coluna_dia_vencimento_aluno_existe

def salvar_plano(dados, plano_id, fallback_supabase):
    """Cria ou atualiza plano; retorna o id quando cria pelo ORM.

    O DDL real exige ``slug`` unico e ``duracao_meses``, que o
    formulario nao pede: na criacao, o slug nasce do nome (com
    sufixo se ja existir, no caminho ORM) e a duracao e mensal.
    Os dois campos tambem vao no fallback, porque sem eles o insert
    atual seria recusado pelo banco.
    """
    dados = _carimbar(dict(dados))
    if plano_id:
        def escrita():
            agora = timezone.now()
            return _filtrar_tenant(
                PlanoEspelho.objects.using(ALIAS_ERP)).filter(
                id=int(plano_id)
            ).update(
                nome=dados["nome"],
                valor_mensal=_decimal(dados["valor_mensal"]),
                matricula=_decimal(dados.get("matricula") or 0),
                atualizado_em=agora,
            )

        return _escrever(
            "plano (edicao)", escrita,
            lambda: fallback_supabase(dados), idempotente=True)

    dados.setdefault("slug", slugify(dados["nome"]) or "plano")
    dados.setdefault("duracao_meses", 1)

    def escrita():
        slug_base = dados["slug"]
        slug = slug_base
        sufixo = 2
        while PlanoEspelho.objects.using(ALIAS_ERP).filter(
                slug=slug).exists():
            slug = f"{slug_base}-{sufixo}"
            sufixo += 1
        agora = timezone.now()
        plano = PlanoEspelho.objects.using(ALIAS_ERP).create(
            slug=slug,
            nome=dados["nome"],
            duracao_meses=dados["duracao_meses"],
            valor_mensal=_decimal(dados["valor_mensal"]),
            matricula=_decimal(dados.get("matricula") or 0),
            criado_em=agora,
            atualizado_em=agora,
            academia_id=dados.get("academia_id"),
        )
        return plano.id

    return _escrever(
        "plano (criacao)", escrita, lambda: fallback_supabase(dados))

def agendar_aula_experimental(dados, fallback_supabase):
    """Agenda aula experimental; retorna o id quando cria pelo ORM."""
    dados = _carimbar(dict(dados))
    # Pre-0012 o payload nao cita as colunas do funil.
    from ..leituras_orm import coluna_conversao_aula_existe
    if not coluna_conversao_aula_existe():
        for campo in ("cod_aluno_convertido",
                      "presenca_registrada_em",
                      "presenca_registrada_por", "convertida_em"):
            dados.pop(campo, None)

    def escrita():
        aula = AulaExperimentalEspelho.objects.using(ALIAS_ERP).create(
            criado_em=timezone.now(), **dados)
        return aula.id

    return _escrever(
        "aula experimental", escrita,
        lambda: fallback_supabase(dados))


def atualizar_aula_experimental(aula_id, dados, fallback_supabase,
                                status_diferente_de=None):
    """Atualiza status/vinculo da aula (idempotente, no tenant).

    Pre-0012 so o status e gravado: as colunas do funil nao
    existem e a conversao ja foi recusada no servico.
    """
    dados = dict(dados)
    dados.pop("academia_id", None)
    from ..leituras_orm import coluna_conversao_aula_existe
    if not coluna_conversao_aula_existe():
        for campo in ("cod_aluno_convertido",
                      "presenca_registrada_em",
                      "presenca_registrada_por", "convertida_em"):
            dados.pop(campo, None)
    if not dados:
        return 0

    def escrita():
        consulta = _filtrar_tenant(
            AulaExperimentalEspelho.objects.using(ALIAS_ERP)).filter(
            id=int(aula_id))
        if status_diferente_de:
            # M11: trava otimista; convertida e terminal mesmo em
            # corrida entre presenca e conversao.
            consulta = consulta.exclude(status=status_diferente_de)
        return consulta.update(**dados)

    return _escrever(
        "aula experimental (atualizacao)", escrita,
        lambda: fallback_supabase(dados), idempotente=True)

def _status_aluno_texto(valor):
    """Status do aluno no formato unico da coluna varchar."""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    texto = _texto(valor).lower()
    if texto in ("true", "1", "ativo", "sim"):
        return "true"
    if texto in ("false", "0", "inativo", "nao", "não"):
        return "false"
    return None

def _preparar_aluno(dados):
    preparado = {
        "nome": _texto(dados.get("nome")),
        "sobrenome": _opcional(dados.get("sobrenome")),
        "documento": _opcional(dados.get("documento")),
        "email": _opcional(dados.get("email")),
        "telefone": _opcional(dados.get("telefone")),
        "Cod_instrutor": _inteiro(
            dados.get("Cod_instrutor", dados.get("cod_instrutor"))),
        "status": _status_aluno_texto(dados.get("status")),
        "data_nascimento": dados.get("data_nascimento") or None,
        "sexo": _opcional(dados.get("sexo")),
        "Cod_plano": _inteiro(
            dados.get("Cod_plano", dados.get("cod_plano"))),
    }
    if dados.get("foto"):
        preparado["foto"] = dados["foto"]
    if dados.get("observacoes"):
        preparado["observacoes"] = dados["observacoes"]
    # Dia proprio de vencimento (0023): pre-0023 o servico ja
    # recusou dia preenchido; aqui a coluna nem e citada.
    if dados.get("dia_vencimento") not in (None, "") and \
            coluna_dia_vencimento_aluno_existe():
        preparado["dia_vencimento"] = _inteiro(
            dados.get("dia_vencimento"))
    # B02: ID_auth nunca vem do formulario nem do e-mail. Vinculo
    # so nasce no aceite do convite de primeiro acesso.
    return preparado

def criar_aluno(dados, fallback):
    """Cadastra aluno; retorna cod_aluno pelo ORM.

    O aluno nasce sem login (``ID_auth`` nulo), mesmo se ja existir
    conta com o mesmo e-mail: e-mail digitado nao prova posse da
    caixa. O login nasce no aceite do convite de primeiro acesso
    emitido pelo admin (B02).
    """
    preparado = _carimbar(_preparar_aluno(dados))

    def escrita():
        _exigir_tenant(InstrutorEspelho, "cod_instrutor",
                       preparado["Cod_instrutor"], "instrutor")
        _exigir_tenant(PlanoEspelho, "id",
                       preparado["Cod_plano"], "plano")
        campos = {
            "academia_id": preparado.get("academia_id"),
            "nome": preparado["nome"],
            "sobrenome": preparado["sobrenome"],
            "documento": preparado["documento"],
            "email": preparado["email"],
            "telefone": preparado["telefone"],
            "cod_instrutor_id": preparado["Cod_instrutor"],
            "status": preparado["status"],
            "data_nascimento": preparado["data_nascimento"],
            "sexo": preparado["sexo"],
            "cod_plano_id": preparado["Cod_plano"],
            "foto": preparado.get("foto"),
            "observacoes": preparado.get("observacoes"),
            **({"dia_vencimento": preparado["dia_vencimento"]}
               if "dia_vencimento" in preparado else {}),
            "id_auth": None,
        }
        aluno = AlunoEspelho.objects.using(ALIAS_ERP).create(**campos)
        return aluno.cod_aluno

    return _escrever(
        "aluno (cadastro)", escrita,
        lambda: fallback(preparado))

def _preparar_edicao(dados, mapa):
    """Edicao sem apagar: campo vazio/ausente nao entra no update."""
    preparado = {}
    for chave, valor in dict(dados).items():
        if valor is None or (isinstance(valor, str)
                             and not valor.strip()):
            continue
        preparado[mapa.get(chave, chave)] = valor
    return preparado

def atualizar_aluno(cod_aluno, dados, fallback):
    """Atualiza aluno (idempotente); retorna linhas alteradas."""
    # Dia vazio explicito = voltar ao padrao da academia (nulo);
    # campo ausente mantem o dia atual. _preparar_edicao apaga
    # vazios, entao o limpar entra depois, so com a coluna 0023.
    limpar_dia = ("dia_vencimento" in dados
                  and dados.get("dia_vencimento") in (None, "")
                  and coluna_dia_vencimento_aluno_existe())
    preparado = _preparar_edicao(dados, {})
    if limpar_dia:
        preparado["dia_vencimento"] = None
    elif "dia_vencimento" in preparado:
        dia = _inteiro(preparado["dia_vencimento"])
        if dia is None or not coluna_dia_vencimento_aluno_existe():
            preparado.pop("dia_vencimento")
        else:
            preparado["dia_vencimento"] = dia
    # B02: edicao nunca vincula/desvincula login.
    preparado.pop("ID_auth", None)
    preparado.pop("id_auth", None)
    preparado.pop("academia_id", None)
    if "status" in preparado:
        status = _status_aluno_texto(preparado["status"])
        if status is None:
            preparado.pop("status")
        else:
            preparado["status"] = status
    for campo in ("Cod_instrutor", "Cod_plano"):
        if campo in preparado:
            valor = _inteiro(preparado[campo])
            if valor is None:
                preparado.pop(campo)
            else:
                preparado[campo] = valor
    if not preparado:
        return 0

    def escrita():
        campos = {}
        for chave, valor in preparado.items():
            campos[{
                "Cod_instrutor": "cod_instrutor_id",
                "Cod_plano": "cod_plano_id",
            }.get(chave, chave)] = valor
        _exigir_tenant(InstrutorEspelho, "cod_instrutor",
                       campos.get("cod_instrutor_id"), "instrutor")
        _exigir_tenant(PlanoEspelho, "id",
                       campos.get("cod_plano_id"), "plano")
        return _filtrar_tenant(
            AlunoEspelho.objects.using(ALIAS_ERP)).filter(
            cod_aluno=cod_aluno).update(**campos)

    return _escrever(
        "aluno (edicao)", escrita,
        lambda: fallback(preparado), idempotente=True)

def _preparar_instrutor(dados):
    # num_confef/telefone/funcao sao NOT NULL no DDL, mas o
    # formulario os trata como opcionais: vazio grava texto vazio,
    # nunca None recusado pelo banco.
    preparado = {
        "nome": _texto(dados.get("nome")),
        "sobrenome": _opcional(dados.get("sobrenome")),
        "num_confef": _texto(dados.get("num_confef")),
        "telefone": _texto(dados.get("telefone")),
        "funcao": _texto(dados.get("funcao")),
        "email": _opcional(dados.get("email")),
        "status": dados.get("status", True),
    }
    if dados.get("data_admissao"):
        preparado["data_admissao"] = dados["data_admissao"]
    # B02: ID_auth nunca vem do formulario nem do e-mail. Vinculo
    # so nasce no aceite do convite de primeiro acesso.
    return preparado

def criar_instrutor(dados, fallback):
    """Cadastra instrutor; retorna cod_instrutor pelo ORM.

    Nasce sem login, como o aluno: ``ID_auth`` so e preenchido no
    aceite do convite de primeiro acesso (B02), nunca pelo e-mail.
    """
    preparado = _carimbar(_preparar_instrutor(dados))
    if not coluna_sobrenome_instrutor_existe():
        # Pre-0010: payload sem a coluna que o banco nao tem.
        # O servico recusa sobrenome preenchido antes daqui,
        # entao nada se perde em silencio.
        preparado.pop("sobrenome", None)

    def escrita():
        campos = {
            "academia_id": preparado.get("academia_id"),
            "nome": preparado["nome"],
            "sobrenome": preparado.get("sobrenome"),
            "num_confef": preparado["num_confef"],
            "telefone": preparado["telefone"],
            "funcao": preparado["funcao"],
            "email": preparado["email"],
            "status": preparado["status"],
            "data_admissao": preparado.get("data_admissao"),
            "id_auth_id": None,
        }
        if not coluna_sobrenome_instrutor_existe():
            # INSERT com sobrenome=None pediria a coluna pre-0010.
            campos.pop("sobrenome", None)
        instrutor = InstrutorEspelho.objects.using(ALIAS_ERP).create(
            **campos)
        return instrutor.cod_instrutor

    return _escrever(
        "instrutor (cadastro)", escrita,
        lambda: fallback(preparado))

def atualizar_instrutor(cod_instrutor, dados, fallback):
    """Atualiza instrutor (idempotente); retorna linhas alteradas."""
    preparado = _preparar_edicao(dados, {})
    # B02: edicao nunca vincula/desvincula login.
    preparado.pop("ID_auth", None)
    preparado.pop("id_auth", None)
    preparado.pop("academia_id", None)
    if not coluna_sobrenome_instrutor_existe():
        preparado.pop("sobrenome", None)
    if not preparado:
        return 0

    def escrita():
        campos = dict(preparado)
        return _filtrar_tenant(
            InstrutorEspelho.objects.using(ALIAS_ERP)).filter(
            cod_instrutor=cod_instrutor).update(**campos)

    return _escrever(
        "instrutor (edicao)", escrita,
        lambda: fallback(preparado), idempotente=True)

_MODELOS_EXCLUSAO = {
    "aluno": (AlunoEspelho, "cod_aluno", "false"),
    "instrutor": (InstrutorEspelho, "cod_instrutor", False),
}


def excluir_ou_inativar(tabela, codigo, fallback):
    """Exclui; se vinculo (FK) impedir, inativa. Retorna o modo.

    ``'excluido'`` ou ``'inativado'``. Historico financeiro,
    avaliativo e de treinos nunca e apagado para forcar a exclusao:
    com vinculo, o registro fica inativo, como ja era. Repetir a
    operacao leva ao mesmo estado, por isso o fallback e seguro.
    """
    modelo, pk, status_inativo = _MODELOS_EXCLUSAO[tabela]

    def escrita():
        try:
            apagados, _detalhe = _filtrar_tenant(
                modelo.objects.using(ALIAS_ERP)).filter(
                **{pk: codigo}).delete()
            if not apagados:
                raise ValueError("registro fora da academia")
            return "excluido"
        except IntegrityError:
            atingidos = _filtrar_tenant(
                modelo.objects.using(ALIAS_ERP)).filter(
                **{pk: codigo}).update(status=status_inativo)
            if not atingidos:
                raise ValueError("registro fora da academia")
            return "inativado"

    return _escrever(
        f"{tabela} (excluir/inativar)", escrita, fallback,
        idempotente=True)
