"""Gravacao transacional do lote de importacao (idempotente)."""

from .base import *  # noqa: F401,F403
from .base import ErroImportacao, alias, tabelas_disponiveis, _chave, _texto, _digitos
from .validacao import validar, _email_placeholder, _pendencias_do_item
from ...core import leituras_orm
from .conferencia import conferencia_pos_importacao

def importar(academia, linhas, arquivo_hash, nome_arquivo, ator,
             ator_rotulo=""):
    """Grava o lote validado, transacional. Devolve o lote.

    H05: a linha da academia e travada (select_for_update) e a
    validacao roda de novo dentro da transacao, sobre o estado
    que a trava enxerga. Duas importacoes da mesma academia
    serializam: a segunda revalida limite/duplicidades ja com a
    primeira gravada, nunca as duas aprovam no mesmo retrato.
    """
    if not tabelas_disponiveis():
        raise ErroImportacao(
            "Importacao aguardando a migration 0008 ser aplicada "
            "no passo de migrations.")
    if any(i.get("tipo") == "instrutor" and
           (i.get("sobrenome") or "").strip() for i in linhas) \
            and not leituras_orm.coluna_sobrenome_instrutor_existe():
        raise ErroImportacao(
            "Sobrenome de instrutor na planilha aguarda a "
            "migration 0010 ser aplicada. Nada foi gravado.")
    uso = alias()
    with transaction.atomic(using=uso):
        academia = Academia.objects.using(uso).select_for_update(
            ).filter(pk=academia.pk).first() or academia
        if academia.somente_leitura:
            raise ErroImportacao(
                "Periodo de teste encerrado: a academia esta "
                "somente leitura e nao importa ate assinar.")
        if not academia.operante:
            raise ErroImportacao(
                "Academia suspensa ou cancelada.")
        previa = validar(academia, linhas)
        if previa["erros"]:
            mensagens = "; ".join(
                erro["mensagem"] for erro in previa["erros"][:3])
            raise ErroImportacao(
                "A planilha tem erros; corrija e faca a previa "
                f"de novo. Nada foi gravado. {mensagens}")
        preparados = previa["preparados"]
        lote = LoteImportacao.objects.using(uso).create(
            academia=academia, ator=ator,
            ator_rotulo=ator_rotulo or getattr(
                ator, "username", "") or "",
            arquivo_hash=arquivo_hash,
            nome_arquivo=(nome_arquivo or "")[:180])
        criados = {"instrutor": {}, "plano": {}, "aluno": {}}
        existentes_cod = {"instrutor": {}, "plano": {}, "aluno": {}}

        def registrar(item, cod_registro, acao, dados=None):
            ItemImportacao.objects.using(uso).create(
                lote=lote, academia=academia,
                entidade=item["tipo"], cod_registro=cod_registro,
                codigo_origem=item.get("codigo_origem", "")[:80],
                acao=acao, dados_iniciais=dados or {})

        def conferencia(item, cod_registro):
            ConferenciaCadastro.objects.using(uso).get_or_create(
                academia=academia, papel=item["tipo"],
                cod_registro=cod_registro,
                defaults={"campos_pendentes": _pendencias_do_item(
                    previa["pendencias"], item)})

        for tipo in ("instrutor", "plano", "aluno"):
            for item in [i for i in preparados if i["tipo"] == tipo]:
                if item["_existente"] is not None:
                    pk = {"instrutor": "cod_instrutor",
                          "plano": "id",
                          "aluno": "cod_aluno"}[tipo]
                    cod = item["_existente"][pk]
                    existentes_cod[tipo][
                        _texto(item.get("codigo_origem")).lower()] = cod
                    # Reimportar nao cria divida/vencimento de
                    # novo: registro existente nao recebe dados
                    # iniciais outra vez (H05).
                    registrar(item, cod,
                              ItemImportacao.Acao.EXISTENTE, {})
                    continue
                cod = _criar_registro_protegido(
                    academia, item, lote, criados, existentes_cod,
                    uso)
                chave = _texto(item.get("codigo_origem")).lower()
                if chave:
                    criados[tipo][chave] = cod
                criados[tipo][_chave(item.get("nome"))] = cod
                registrar(item, cod, ItemImportacao.Acao.CRIADO,
                          _dados_iniciais(item))
                if tipo in ("aluno", "instrutor"):
                    conferencia(item, cod)

        lote.contagens = previa["resumo"]
        lote.conferencia = conferencia_pos_importacao(
            academia, lote)
        lote.save(using=uso, update_fields=[
            "contagens", "conferencia"])
        AuditoriaPlataforma.objects.using(uso).create(
            academia=academia, ator=ator,
            ator_rotulo=ator_rotulo or getattr(
                ator, "username", "") or "",
            acao="importacao_realizada", entidade="lote_importacao",
            entidade_id=str(lote.pk),
            detalhes={"arquivo_hash": arquivo_hash,
                      "resumo": previa["resumo"]})
    return lote

def _dados_iniciais(item):
    if item["tipo"] != "aluno":
        return {}
    return {
        "proximo_vencimento": (
            item["_vencimento"].isoformat()
            if item.get("_vencimento") else None),
        "divida_aberta": str(item.get("_divida") or Decimal("0")),
    }

def _resolver_ref(referencia, tipo, criados, existentes_cod):
    if referencia is None:
        return None
    pk = {"instrutor": "cod_instrutor", "plano": "id"}[tipo]
    if pk in referencia and referencia.get(pk):
        return referencia[pk]
    for chave in (_texto(referencia.get("codigo_origem")).lower(),
                  _chave(referencia.get("nome"))):
        if chave in criados[tipo]:
            return criados[tipo][chave]
        if chave in existentes_cod[tipo]:
            return existentes_cod[tipo][chave]
    return None

def _criar_registro(academia, item, lote, criados, existentes_cod,
                    uso):
    tipo = item["tipo"]
    comum = {
        "academia_id": academia.pk,
        "codigo_origem": item.get("codigo_origem") or None,
        "lote_importacao_id": lote.pk,
    }
    if tipo == "instrutor":
        nome_i = item["nome"]
        sobrenome_i = item.get("sobrenome") or ""
        if not sobrenome_i and " " in nome_i and \
                leituras_orm.coluna_sobrenome_instrutor_existe():
            nome_i, sobrenome_i = nome_i.split(" ", 1)
        campos_i = {}
        if leituras_orm.coluna_sobrenome_instrutor_existe():
            campos_i["sobrenome"] = sobrenome_i or None
        registro = InstrutorEspelho.objects.using(uso).create(
            nome=nome_i[:100], **campos_i,
            num_confef=(item.get("num_confef") or "")[:100],
            telefone=(item.get("telefone") or "")[:100],
            funcao=(item.get("funcao") or "")[:100],
            data_admissao=item.get("_data_admissao"),
            status=item.get("_status"),
            email=item.get("email") or None,
            id_auth_id=None, **comum)
        return registro.cod_instrutor
    if tipo == "plano":
        slug_base = slugify(item["nome"]) or "plano"
        slug = slug_base
        sufixo = 2
        while PlanoEspelho.objects.using(uso).filter(
                slug=slug).exists():
            slug = f"{slug_base}-{academia.pk}-{sufixo}"
            sufixo += 1
        registro = PlanoEspelho.objects.using(uso).create(
            slug=slug, nome=item["nome"],
            duracao_meses=item.get("_duracao") or 1,
            valor_mensal=item["_valor"],
            matricula=item.get("_matricula") or Decimal("0"),
            criado_em=timezone.now(), atualizado_em=timezone.now(),
            **comum)
        return registro.pk
    cod_instrutor = _resolver_ref(
        item.get("_instrutor_ref"), "instrutor", criados,
        existentes_cod)
    cod_plano = _resolver_ref(
        item.get("_plano_ref"), "plano", criados, existentes_cod)
    if not cod_instrutor or not cod_plano:
        raise ErroImportacao(
            "Referencia de plano/instrutor nao resolvida; nada "
            "foi gravado.")
    nome = item["nome"]
    sobrenome = item.get("sobrenome") or ""
    if not sobrenome and " " in nome:
        nome, sobrenome = nome.split(" ", 1)
    registro = AlunoEspelho.objects.using(uso).create(
        nome=nome[:100], sobrenome=sobrenome or None,
        documento=_digitos(item.get("documento")) or None,
        email=(item.get("email")
               or _email_placeholder(academia, item))[:100],
        telefone=(item.get("telefone") or "")[:20] or None,
        cod_instrutor_id=cod_instrutor,
        status="true" if item.get("_status") else "false",
        data_nascimento=item.get("_data_nascimento"),
        sexo=item.get("sexo") or None,
        cod_plano_id=cod_plano,
        observacoes=item.get("observacoes") or None,
        id_auth=None, **comum)
    return registro.cod_aluno


def _criar_registro_protegido(academia, item, lote, criados,
                              existentes_cod, uso):
    """Cria com savepoint; colisao global vira recusa clara.

    E-mail/documento de aluno e slug de plano sao unicos
    globais no DDL atual: colidir com registro fora desta
    academia nao derruba o lote com erro cru nem revela de
    quem e o registro. Slug tenta o proximo sufixo; aluno
    aborta o lote inteiro com a causa nomeada (H05).
    """
    if item["tipo"] == "plano":
        for _tentativa in range(5):
            try:
                with transaction.atomic(using=uso):
                    return _criar_registro(
                        academia, item, lote, criados,
                        existentes_cod, uso)
            except IntegrityError:
                continue
        raise ErroImportacao(
            "Nao foi possivel gerar um identificador unico "
            "para o plano. Nada foi gravado.")
    try:
        with transaction.atomic(using=uso):
            return _criar_registro(
                academia, item, lote, criados, existentes_cod,
                uso)
    except IntegrityError as exc:
        if item["tipo"] == "aluno":
            campo = None
            email = (item.get("email") or "").strip().lower()
            documento = _digitos(item.get("documento"))
            if email and AlunoEspelho.objects.using(uso).filter(
                    email=email).exists():
                campo = "e-mail"
            elif documento and AlunoEspelho.objects.using(
                    uso).filter(documento=documento).exists():
                campo = "documento"
            if campo:
                raise ErroImportacao(
                    f"Ja existe aluno com este {campo} no "
                    "sistema. Nada foi gravado; corrija a "
                    "planilha ou reimporte pelo codigo_origem "
                    "do registro existente.") from exc
        raise ErroImportacao(
            "Um registro da planilha colidiu com dado ja "
            "existente no sistema. Nada foi gravado; confira "
            "duplicidades e tente de novo.") from exc
