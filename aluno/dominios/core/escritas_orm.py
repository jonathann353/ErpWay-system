"""Escritas da Fase 1 pelo ORM, com fallback seguro sem duplicar.

As tabelas ERP-only (``planos``, ``pagamentos``, ``notificacoes``,
``aulas_experimentais`` e ``auth_user``) migraram primeiro. Esta
etapa adiciona as escritas compartilhadas ``aluno``, ``instrutor``,
``treino``, ``exercicio`` e ``avaliacao_fisica``, antes feitas pela
API Flask ou direto no Supabase. Nao ha dual-write: cada escrita vai
para um caminho so. O fallback de cada funcao reproduz o caminho
anterior na view (API Flask ou Supabase, conforme a escrita).

Regra do fallback, para nunca duplicar Pix, pagamento, notificacao,
agenda, plano, usuario, aluno, instrutor, treino, exercicio ou
avaliacao:

- Sem o alias ``erp`` configurado, a escrita usa o caminho Supabase
  atual, sem mudanca visivel.
- Com ORM configurado, a conexao e conferida antes de qualquer
  escrita (``ensure_connection``). Se ela nao abre, nenhuma escrita
  foi tentada e o fallback Supabase, que grava no mesmo banco, e
  seguro.
- Depois que a escrita ORM comeca, falha em insercao NAO cai para o
  Supabase: o resultado e ambiguo (pode ter gravado) e repetir
  duplicaria. A excecao sobe para o tratamento que a view ja tinha.
- Atualizacoes idempotentes (status do pagamento, notificacao lida,
  edicao de plano/aluno/instrutor, hash de senha, exercicio/treino
  concluido, excluir-ou-inativar) podem cair para o caminho anterior
  mesmo apos falha, porque repetir leva ao mesmo estado final.
- O registro do Pix e idempotente pela chave unica
  ``mp_payment_id``: ``get_or_create`` nunca cria segundo registro
  para o mesmo pagamento do Mercado Pago, nem na repeticao da view.
"""

import logging
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connections
from django.utils import timezone
from django.utils.text import slugify

from ..pagamentos import pix as pix_mod
from ..core import tenant
from ..core.leituras_orm import (
    ALIAS_ERP, _filtrar_tenant, coluna_tenant_existe, orm_configurado)
from ...models_espelho import (
    AlunoEspelho,
    AulaExperimentalEspelho,
    AvaliacaoFisicaEspelho,
    ExercicioEspelho,
    InstrutorEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    PlanoEspelho,
    TreinoEspelho,
)

logger = logging.getLogger(__name__)

STATUS_APROVADO = pix_mod.STATUS_APROVADO


def _conexao_disponivel():
    """True se a conexao ORM abre antes de qualquer escrita."""
    try:
        connections[ALIAS_ERP].ensure_connection()
        return True
    except Exception as erro:
        logger.warning(
            "Conexao ORM indisponivel antes da escrita (%s); "
            "usando fallback Supabase",
            type(erro).__name__,
        )
        return False


def _escrever(descricao, escrita_orm, fallback_supabase,
              idempotente=False):
    """Escreve pelo ORM quando seguro; senao, pelo caminho atual.

    ``fallback_supabase`` e chamado sem argumentos; quem precisa de
    dados enriquecidos (slug do plano, carimbo do pagamento) fecha o
    lambda sobre o dict ja preparado pela funcao chamadora.
    """
    if not orm_configurado():
        return fallback_supabase()
    if not _conexao_disponivel():
        return fallback_supabase()
    try:
        return escrita_orm()
    except Exception as erro:
        if idempotente:
            logger.warning(
                "Escrita ORM idempotente de %s falhou (%s); "
                "usando fallback Supabase",
                descricao,
                type(erro).__name__,
            )
            return fallback_supabase()
        # Insercao com resultado ambiguo: repetir no Supabase pode
        # duplicar. Registra so a classe do erro e propaga.
        logger.warning(
            "Escrita ORM de %s falhou (%s); sem fallback para nao "
            "duplicar",
            descricao,
            type(erro).__name__,
        )
        raise


def _carimbar(dados):
    """Grava academia_id do escopo no payload (B01).

    Sem escopo ativo nao mexe; com escopo, o tenant do servidor
    vence qualquer valor vindo do formulario. Antes da migration
    0006 a coluna nao existe: nao carimba para nao quebrar a
    escrita atual (isolamento ativa ao aplicar a 0006).
    """
    if tenant.ativo() and coluna_tenant_existe():
        dados["academia_id"] = tenant.academia_id()
    return dados


def _exigir_tenant(modelo, pk_campo, codigo, rotulo):
    """Relacao cruzada recusada: registro precisa ser do tenant."""
    if not tenant.ativo() or not coluna_tenant_existe() or codigo is None:
        return
    existe = _filtrar_tenant(
        modelo.objects.using(ALIAS_ERP)).filter(
        **{pk_campo: codigo}).exists()
    if not existe:
        raise ValueError(f"{rotulo} fora da academia da sessao")


def _decimal(valor):
    return Decimal(str(valor))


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

    def escrita():
        aula = AulaExperimentalEspelho.objects.using(ALIAS_ERP).create(
            criado_em=timezone.now(), **dados)
        return aula.id

    return _escrever(
        "aula experimental", escrita,
        lambda: fallback_supabase(dados))


def gravar_notificacoes(linhas, fallback_supabase):
    """Grava as notificacoes de uma vez; retorna quantas foram."""
    linhas = [_carimbar(dict(linha)) for linha in linhas]
    if not linhas:
        return 0

    def escrita():
        agora = timezone.now()
        NotificacaoEspelho.objects.using(ALIAS_ERP).bulk_create([
            NotificacaoEspelho(criado_em=agora, **linha)
            for linha in linhas
        ])
        return len(linhas)

    return _escrever(
        "notificacoes", escrita, lambda: fallback_supabase(linhas))


def marcar_notificacoes_lidas(papel, codigo, ids, fallback_supabase):
    """Marca lidas so as do destinatario; retorna quantas mudaram.

    O escopo por papel/codigo e decidido pela view a partir da
    sessao, nunca pelo cliente. Admin e destinatario unico com
    codigo nulo, como na leitura.
    """
    def escrita():
        query = _filtrar_tenant(
            NotificacaoEspelho.objects.using(ALIAS_ERP)).filter(
            destinatario_papel=papel, lida=False)
        if papel == "admin":
            query = query.filter(destinatario_codigo__isnull=True)
        else:
            query = query.filter(destinatario_codigo=codigo)
        if ids:
            query = query.filter(id__in=ids)
        return query.update(lida=True, lida_em=timezone.now())

    return _escrever(
        "notificacoes lidas", escrita, fallback_supabase,
        idempotente=True)


def registrar_pagamento(registro, fallback_supabase):
    """Registra o Pix gerado, idempotente por ``mp_payment_id``.

    Se o registro ja existe (repeticao apos falha ambigua, webhook
    que chegou antes), devolve o existente sem sobrescrever status
    nem QR: valor velho nunca se passa pelo atual e aprovado nunca
    volta a pendente por esta via. ``data_pagamento`` nasce nula:
    pendente nao prova pagamento (o default ``now()`` do DDL e a
    divergencia conhecida); quem aprova carimba em
    :func:`atualizar_status_pagamento`.
    """
    registro = _carimbar(dict(registro))

    def escrita():
        agora = timezone.now()
        padroes = {
            "aluno_id": registro["aluno"],
            "email": registro["email"],
            "valor": _decimal(registro["valor"]),
            "status": registro.get("status") or "pending",
            "qr_code": registro.get("qr_code"),
            "qr_code_base64": registro.get("qr_code_base64"),
            "criado_em": agora,
            "atualizado_em": agora,
            "data_pagamento": None,
            "academia_id": registro.get("academia_id"),
        }
        try:
            pagamento, _criado = PagamentoEspelho.objects.using(
                ALIAS_ERP).get_or_create(
                    mp_payment_id=str(registro["mp_payment_id"]),
                    defaults=padroes)
        except IntegrityError:
            # Corrida entre duas gravacoes do mesmo Pix: a chave
            # unica ja decidiu; devolve o registro vencedor.
            pagamento = PagamentoEspelho.objects.using(ALIAS_ERP).get(
                mp_payment_id=str(registro["mp_payment_id"]))
        return pagamento.id

    return _escrever(
        "pagamento (registro do Pix)", escrita,
        lambda: fallback_supabase(registro))


def atualizar_status_pagamento(mp_payment_id, status, fallback_supabase):
    """Transicao de estado do Pix; retorna True se mudou (B06).

    Maquina de estados de ``aluno/pix.py``: a atualizacao e
    condicional ao status atual (``status__in`` origens
    permitidas), entao webhook repetido/concorrente muda uma
    vez so, terminal nunca regride e aprovado nunca volta a
    pendente. Aprovado carimba ``data_pagamento``; os demais
    status nao apagam carimbo existente. O fallback recebe
    ``_status_atuais`` para aplicar a mesma condicao no Supabase.
    """
    destino = pix_mod.normalizar_status(status)
    origens = pix_mod.origens_permitidas(destino)
    if not origens:
        return False
    agora = timezone.now()
    dados = {"status": destino, "_status_atuais": list(origens),
             "atualizado_em": agora.isoformat()}
    if destino in STATUS_APROVADO:
        dados["data_pagamento"] = agora.isoformat()

    def escrita():
        campos = {"status": destino, "atualizado_em": agora}
        if destino in STATUS_APROVADO:
            campos["data_pagamento"] = agora
        linhas = _filtrar_tenant(
            PagamentoEspelho.objects.using(ALIAS_ERP)).filter(
            mp_payment_id=str(mp_payment_id),
            status__in=origens).update(**campos)
        return bool(linhas)

    resultado = _escrever(
        "pagamento (status)", escrita,
        lambda: fallback_supabase(dados), idempotente=True)
    if isinstance(resultado, bool):
        return resultado
    # Fallback Supabase devolve a resposta do PostgREST: mudou
    # somente se alguma linha casou a condicao de status.
    linhas = getattr(resultado, "data", None)
    if isinstance(linhas, list):
        return bool(linhas)
    return bool(resultado)


def _linha_pagamento_dict(pagamento):
    return {
        "id": pagamento.id,
        "aluno": pagamento.aluno_id,
        "email": pagamento.email,
        "valor": pagamento.valor,
        "status": pagamento.status,
        "mp_payment_id": pagamento.mp_payment_id,
        "qr_code": pagamento.qr_code,
        "qr_code_base64": pagamento.qr_code_base64,
        "criado_em": pagamento.criado_em,
        "academia_id": getattr(pagamento, "academia_id", None),
    }


def registrar_intencao_pix(registro, fallback_supabase):
    """Registra a intencao antes do provedor (B06).

    ``mp_payment_id`` da intencao e deterministico
    (``intencao:<referencia>``) e unico: clique duplo/retry
    encontra a mesma linha em vez de criar outro Pix. Retorna
    ``(linha_dict, criada)``. Falha de insercao ambigua nao cai
    para o fallback (duplicaria a intencao); duplicidade da
    chave unica devolve a linha vencedora.
    """
    registro = _carimbar(dict(registro))

    def escrita():
        agora = timezone.now()
        padroes = {
            "aluno_id": registro["aluno"],
            "email": registro["email"],
            "valor": _decimal(registro["valor"]),
            "status": pix_mod.STATUS_INTENCAO,
            "qr_code": None,
            "qr_code_base64": None,
            "criado_em": agora,
            "atualizado_em": agora,
            "data_pagamento": None,
            "academia_id": registro.get("academia_id"),
        }
        try:
            pagamento, criada = PagamentoEspelho.objects.using(
                ALIAS_ERP).get_or_create(
                    mp_payment_id=str(registro["mp_payment_id"]),
                    defaults=padroes)
        except IntegrityError:
            pagamento = PagamentoEspelho.objects.using(ALIAS_ERP).get(
                mp_payment_id=str(registro["mp_payment_id"]))
            criada = False
        return _linha_pagamento_dict(pagamento), criada

    return _escrever(
        "pagamento (intencao Pix)", escrita,
        lambda: fallback_supabase(registro))


def concluir_intencao_pix(referencia, registro, fallback_supabase):
    """Troca a intencao pelo Pix real do provedor (B06).

    Atualizacao condicional (so a linha ainda em intencao): se
    o webhook chegou antes e ja criou/completou o registro,
    devolve False sem sobrescrever status nem QR.
    """
    registro = _carimbar(dict(registro))
    mp_intencao = pix_mod.mp_id_intencao(referencia)

    def escrita():
        agora = timezone.now()
        linhas = _filtrar_tenant(
            PagamentoEspelho.objects.using(ALIAS_ERP)).filter(
            mp_payment_id=mp_intencao,
            status=pix_mod.STATUS_INTENCAO).update(
            mp_payment_id=str(registro["mp_payment_id"]),
            status=pix_mod.normalizar_status(
                registro.get("status") or "pending"),
            qr_code=registro.get("qr_code"),
            qr_code_base64=registro.get("qr_code_base64"),
            atualizado_em=agora)
        return bool(linhas)

    resultado = _escrever(
        "pagamento (conclusao da intencao)", escrita,
        lambda: fallback_supabase(registro), idempotente=True)
    if isinstance(resultado, bool):
        return resultado
    linhas = getattr(resultado, "data", None)
    return bool(linhas) if isinstance(linhas, list) else bool(resultado)


def liberar_intencao_pix(referencia, fallback_supabase):
    """Apaga intencao que nunca virou Pix (provedor recusou).

    So apaga linha ainda em intencao, sem QR: nada pagavel
    existiu. Idempotente.
    """
    mp_intencao = pix_mod.mp_id_intencao(referencia)

    def escrita():
        apagadas, _ = _filtrar_tenant(
            PagamentoEspelho.objects.using(ALIAS_ERP)).filter(
            mp_payment_id=mp_intencao,
            status=pix_mod.STATUS_INTENCAO).delete()
        return bool(apagadas)

    resultado = _escrever(
        "pagamento (liberar intencao)", escrita,
        lambda: fallback_supabase(mp_intencao), idempotente=True)
    if isinstance(resultado, bool):
        return resultado
    linhas = getattr(resultado, "data", None)
    return bool(linhas) if isinstance(linhas, list) else bool(resultado)


def atualizar_senha_usuario(user_id, novo_hash, fallback_supabase):
    """Grava o hash forte migrado no login; retorna linhas."""
    def escrita():
        return get_user_model().objects.using(ALIAS_ERP).filter(
            id=user_id).update(password=novo_hash)

    return _escrever(
        "auth_user (hash de senha)", escrita, fallback_supabase,
        idempotente=True)


def criar_usuario(dados, fallback_supabase):
    """Cria usuario de ``auth_user``; retorna o id pelo ORM.

    A coluna extra ``possui_pagamento`` nao e escrita aqui, como na
    leitura: vale o default do banco. ``date_joined`` nasce com
    carimbo ciente de fuso no caminho ORM.
    """
    dados = dict(dados)

    def escrita():
        campos = {
            chave: dados[chave]
            for chave in (
                "username", "email", "password", "is_superuser",
                "is_staff", "is_active", "first_name", "last_name",
            )
            if chave in dados
        }
        campos["date_joined"] = timezone.now()
        usuario = get_user_model().objects.using(ALIAS_ERP).create(
            **campos)
        return usuario.id

    return _escrever(
        "auth_user (cadastro)", escrita,
        lambda: fallback_supabase(dados))


# --- Escritas compartilhadas (antes API Flask/Supabase direto) -----
# O fallback de cada funcao reproduz o caminho anterior na view e
# recebe os dados ja normalizados (status do aluno como texto
# 'true'/'false', que e o formato da coluna varchar no DDL real;
# campo vazio de edicao removido, para nunca apagar dado).


def _texto(valor):
    return str(valor).strip() if valor is not None else ""


def _opcional(valor):
    texto = _texto(valor)
    return texto or None


def _inteiro(valor):
    try:
        return int(valor) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None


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
    preparado = _preparar_edicao(dados, {})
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

    def escrita():
        campos = {
            "academia_id": preparado.get("academia_id"),
            "nome": preparado["nome"],
            "num_confef": preparado["num_confef"],
            "telefone": preparado["telefone"],
            "funcao": preparado["funcao"],
            "email": preparado["email"],
            "status": preparado["status"],
            "data_admissao": preparado.get("data_admissao"),
            "id_auth_id": None,
        }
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
            _filtrar_tenant(modelo.objects.using(ALIAS_ERP)).filter(
                **{pk: codigo}).delete()
            return "excluido"
        except IntegrityError:
            _filtrar_tenant(modelo.objects.using(ALIAS_ERP)).filter(
                **{pk: codigo}).update(status=status_inativo)
            return "inativado"

    return _escrever(
        f"{tabela} (excluir/inativar)", escrita, fallback,
        idempotente=True)


def criar_treino(dados, fallback):
    """Cria treino; retorna cod_treino gerado pelo banco no ORM.

    A PK tem sequence no DDL: o sorteio no cliente que a API exigia
    nao entra no caminho ORM (risco de colisao aposentado). O
    fallback recebe os dados como estavam, incluindo um eventual
    ``cod_treino`` do cliente, porque a rota antiga o espera.
    """
    preparado = _carimbar(dict(dados))

    def escrita():
        _exigir_tenant(AlunoEspelho, "cod_aluno",
                       _inteiro(preparado["cod_aluno"]), "aluno")
        _exigir_tenant(InstrutorEspelho, "cod_instrutor",
                       _inteiro(preparado["cod_instrutor"]), "instrutor")
        treino = TreinoEspelho.objects.using(ALIAS_ERP).create(
            tipo_treino=preparado["tipo_treino"],
            cod_aluno_id=_inteiro(preparado["cod_aluno"]),
            cod_instrutor_id=_inteiro(preparado["cod_instrutor"]),
            objetivo=preparado.get("objetivo") or "",
            observacoes=preparado.get("observacoes") or "",
            data_inicio=preparado.get("data_inicio") or None,
            data_final=preparado.get("data_final") or None,
            conclusao=False,
            dia_semana=preparado.get("dia_semana"),
            criado_em=timezone.now(),
            academia_id=preparado.get("academia_id"),
        )
        return treino.cod_treino

    return _escrever(
        "treino (criacao)", escrita,
        lambda: fallback(preparado))


def criar_exercicios(exercicios, fallback):
    """Cria os exercicios de uma vez; retorna quantos foram.

    No ORM e um unico insert em lote: falha ambigua nao repete no
    fallback, para nao duplicar exercicio no treino. A view valida
    todos os itens antes, para o fallback tambem nao gravar metade
    e falhar no resto por dado invalido.
    """
    preparados = []
    for ex in exercicios:
        preparados.append(_carimbar({
            "cod_treino": _inteiro(ex.get("cod_treino")),
            "exercicio": _texto(ex.get("exercicio")),
            "serie": _inteiro(ex.get("serie")),
            "repeticao": _inteiro(ex.get("repeticao")),
            "intervalo": _texto(ex.get("intervalo")),
            "carga": float(ex.get("carga") or 0),
        }))
    if not preparados:
        return 0

    def escrita():
        for item in preparados:
            _exigir_tenant(TreinoEspelho, "cod_treino",
                           item["cod_treino"], "treino")
        ExercicioEspelho.objects.using(ALIAS_ERP).bulk_create([
            ExercicioEspelho(
                cod_treino_id=item["cod_treino"],
                exercicio=item["exercicio"],
                serie=item["serie"],
                repeticao=item["repeticao"],
                intervalo=item["intervalo"],
                carga=item["carga"],
                concluido=False,
                academia_id=item.get("academia_id"),
            )
            for item in preparados
        ])
        return len(preparados)

    return _escrever(
        "exercicios (criacao)", escrita,
        lambda: fallback(preparados))


def salvar_avaliacao(dados, fallback):
    """Salva avaliacao fisica; retorna o id pelo ORM.

    ``meta`` vazia grava None (a coluna e numeric). O trigger do
    banco recalcula ``imc``; o valor enviado continua o mesmo de
    antes. Altura/peso invalidos sao barrados na view, antes da
    escrita, para nao estourar divisao por zero no trigger.
    """
    preparado = _carimbar({
        "cod_aluno": _inteiro(dados.get("cod_aluno")),
        "cod_instrutor": _inteiro(dados.get("cod_instrutor")),
        "data_avaliacao": dados.get("data_avaliacao"),
        "peso": dados.get("peso"),
        "altura": dados.get("altura"),
        "imc": dados.get("imc"),
        "meta": dados.get("meta"),
        "observacoes": dados.get("observacoes") or "",
    })

    def escrita():
        _exigir_tenant(AlunoEspelho, "cod_aluno",
                       preparado["cod_aluno"], "aluno")
        _exigir_tenant(InstrutorEspelho, "cod_instrutor",
                       preparado["cod_instrutor"], "instrutor")
        avaliacao = AvaliacaoFisicaEspelho.objects.using(
            ALIAS_ERP).create(
                cod_aluno_id=preparado["cod_aluno"],
                cod_instrutor_id=preparado["cod_instrutor"],
                data_avaliacao=preparado["data_avaliacao"],
                peso=_decimal(preparado["peso"]),
                altura=_decimal(preparado["altura"]),
                imc=(_decimal(preparado["imc"])
                     if preparado["imc"] is not None else None),
                meta=(_decimal(preparado["meta"])
                      if preparado["meta"] is not None else None),
                observacoes=preparado["observacoes"],
                academia_id=preparado.get("academia_id"),
            )
        return avaliacao.id

    return _escrever(
        "avaliacao fisica", escrita,
        lambda: fallback(preparado))


def marcar_exercicio_concluido(cod_exercicio, cod_aluno, fallback):
    """Marca exercicio concluido, so do proprio aluno.

    Conclusao e definitiva: a escrita so liga ``concluido``, nunca
    desliga, e o filtro por aluno do treino impede marcar exercicio
    alheio conhecendo o codigo. Retorna linhas alteradas (0 se ja
    estava concluido). Idempotente: fallback seguro.
    """
    def escrita():
        from django.db.models import Q

        return _filtrar_tenant(
            ExercicioEspelho.objects.using(ALIAS_ERP)).filter(
            Q(concluido=False) | Q(concluido__isnull=True),
            cod_exercicio=cod_exercicio,
            cod_treino__cod_aluno_id=cod_aluno,
        ).update(concluido=True)

    return _escrever(
        "exercicio (concluir)", escrita, fallback, idempotente=True)


def sincronizar_conclusao_treino(cod_treino, cod_aluno, conclusao,
                                 fallback):
    """Grava treino.conclusao no escopo do aluno (idempotente)."""
    def escrita():
        return _filtrar_tenant(
            TreinoEspelho.objects.using(ALIAS_ERP)).filter(
            cod_treino=cod_treino,
            cod_aluno_id=cod_aluno,
        ).update(conclusao=bool(conclusao))

    return _escrever(
        "treino (sincronizar conclusao)", escrita, fallback,
        idempotente=True)
