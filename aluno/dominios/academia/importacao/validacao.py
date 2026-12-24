"""Previa da importacao: mesma validacao da gravacao, sem gravar."""

from .base import *  # noqa: F401,F403
from .base import alias, _chave, _texto, _digitos
from .parse import _decimal, _data, _vencimento, _cpf_valido, _email_valido, _status

def _existentes(academia):
    """Registros atuais da academia, indexados p/ duplicidade."""
    uso = alias()
    dados = {}
    campos = {
        "instrutor": ("cod_instrutor", "nome", "email", "telefone",
                      "codigo_origem"),
        "plano": ("id", "nome", "codigo_origem"),
        "aluno": ("cod_aluno", "nome", "email", "telefone",
                  "documento", "status", "cod_plano_id",
                  "codigo_origem"),
    }
    for tipo, modelo, pk in (
            ("instrutor", InstrutorEspelho, "cod_instrutor"),
            ("plano", PlanoEspelho, "id"),
            ("aluno", AlunoEspelho, "cod_aluno")):
        # So campos necessarios: valor_mensal espelho tem
        # precisao maxima do DDL e nao deve ser lido a toa.
        linhas = list(modelo.objects.using(uso).filter(
            academia_id=academia.pk).values(*campos[tipo]))
        dados[tipo] = linhas
    return dados

def _indice(linhas, campo, normalizar):
    indice = {}
    for linha in linhas:
        chave = normalizar(linha.get(campo))
        if chave:
            indice.setdefault(chave, linha)
    return indice

def validar(academia, linhas):
    """Previa completa sem gravar: erros, pendencias e resumo.

    A mesma funcao roda na previa e na confirmacao; o que a
    previa aprova e o que a gravacao executa.
    """
    erros, pendencias = [], []

    def erro(linha, campo, mensagem):
        erros.append({"linha": linha.get("_linha"), "tipo": linha["tipo"],
                      "campo": campo, "mensagem": mensagem,
                      "nome": linha.get("nome", "")})

    def pendencia(linha, campo, mensagem):
        pendencias.append({"linha": linha.get("_linha"),
                           "tipo": linha["tipo"], "campo": campo,
                           "mensagem": mensagem,
                           "nome": linha.get("nome", "")})

    existentes = _existentes(academia)
    por_origem = {
        tipo: _indice(linhas_existentes, "codigo_origem",
                      lambda v: _texto(v).lower())
        for tipo, linhas_existentes in existentes.items()}
    por_nome = {
        tipo: _indice(linhas_existentes, "nome",
                      lambda v: _chave(v))
        for tipo, linhas_existentes in existentes.items()}

    # Duplicados dentro do arquivo.
    vistos = {}
    for linha in linhas:
        if not linha["tipo"]:
            erro(linha, "tipo",
                 "Tipo nao reconhecido: use instrutor, plano ou aluno.")
            continue
        chaves = []
        if linha.get("codigo_origem"):
            chaves.append(("codigo_origem",
                           linha["codigo_origem"].lower()))
        if linha["tipo"] == "aluno":
            if _digitos(linha.get("documento")):
                chaves.append(("documento",
                               _digitos(linha["documento"])))
            if linha.get("email"):
                chaves.append(("email", linha["email"].lower()))
            if len(_digitos(linha.get("telefone"))) >= 10:
                chaves.append(("telefone",
                               _digitos(linha["telefone"])))
        if linha["tipo"] == "instrutor":
            if linha.get("email"):
                chaves.append(("email", linha["email"].lower()))
            if len(_digitos(linha.get("telefone"))) >= 10:
                chaves.append(("telefone",
                               _digitos(linha["telefone"])))
        if linha["tipo"] == "plano" and linha.get("nome"):
            chaves.append(("nome", _chave(linha["nome"])))
        for campo, chave in chaves:
            marcador = (linha["tipo"], campo, chave)
            if marcador in vistos:
                erro(linha, campo,
                     f"Duplicado na planilha (linha "
                     f"{vistos[marcador]}).")
            else:
                vistos[marcador] = linha["_linha"]

    # Referencias resolviveis: arquivo + academia.
    referencias = {"instrutor": {}, "plano": {}}
    for tipo in referencias:
        for linha in linhas:
            if linha["tipo"] != tipo:
                continue
            if linha.get("codigo_origem"):
                referencias[tipo][
                    linha["codigo_origem"].lower()] = linha
            if linha.get("nome"):
                referencias[tipo].setdefault(
                    _chave(linha["nome"]), linha)
        for chave, existente in por_origem[tipo].items():
            referencias[tipo].setdefault(chave, existente)
        for chave, existente in por_nome[tipo].items():
            referencias[tipo].setdefault(chave, existente)

    instrutores_candidatos = (
        [l for l in linhas if l["tipo"] == "instrutor"]
        + existentes["instrutor"])

    preparados = []
    for linha in linhas:
        tipo = linha["tipo"]
        if not tipo:
            continue
        item = dict(linha)
        item["_existente"] = None
        origem = _texto(linha.get("codigo_origem")).lower()
        if origem and origem in por_origem[tipo]:
            item["_existente"] = por_origem[tipo][origem]
        if not linha.get("nome"):
            erro(linha, "nome", "Nome e obrigatorio.")
        status = _status(linha.get("status"))
        if status == "invalido":
            erro(linha, "status",
                 "Status nao reconhecido: use ativo ou inativo.")
            status = None
        item["_status"] = status
        if linha.get("email") and not _email_valido(linha["email"]):
            erro(linha, "email", "E-mail invalido.")

        if tipo == "plano":
            valor = _decimal(linha.get("valor_mensal"))
            if valor is None or valor == "invalido" or valor <= 0:
                erro(linha, "valor_mensal",
                     "Valor mensal do plano e obrigatorio e maior "
                     "que zero.")
            item["_valor"] = valor if isinstance(valor, Decimal) \
                else None
            duracao = _texto(linha.get("duracao_meses"))
            item["_duracao"] = int(duracao) if duracao.isdigit() \
                and int(duracao) > 0 else 1
            matricula = _decimal(linha.get("matricula"))
            item["_matricula"] = matricula if isinstance(
                matricula, Decimal) else Decimal("0")

        if tipo == "instrutor":
            if not linha.get("email"):
                pendencia(linha, "email",
                          "Sem e-mail: convite de acesso fica "
                          "pendente.")
            if len(_digitos(linha.get("telefone"))) < 10:
                pendencia(linha, "telefone",
                          "Telefone ausente ou incompleto.")
            if not linha.get("num_confef"):
                pendencia(linha, "num_confef",
                          "Sem registro profissional (Confef).")
            if not linha.get("funcao"):
                pendencia(linha, "funcao", "Sem funcao informada.")
            admissao = _data(linha.get("data_admissao"))
            if admissao == "invalida":
                erro(linha, "data_admissao",
                     "Data de admissao invalida.")
            item["_data_admissao"] = admissao if isinstance(
                admissao, date) else None
            if status is None:
                item["_status"] = True

        if tipo == "aluno":
            documento = _digitos(linha.get("documento"))
            if documento and not _cpf_valido(documento):
                erro(linha, "documento", "CPF invalido.")
            if not documento:
                pendencia(linha, "documento",
                          "Sem CPF: completar no primeiro acesso.")
            if not linha.get("email"):
                pendencia(linha, "email",
                          "Sem e-mail: convite de acesso fica "
                          "pendente ate completar.")
            if len(_digitos(linha.get("telefone"))) < 10:
                pendencia(linha, "telefone",
                          "Telefone ausente ou incompleto.")
            nascimento = _data(linha.get("data_nascimento"))
            if nascimento == "invalida":
                erro(linha, "data_nascimento",
                     "Data de nascimento invalida.")
            if not nascimento:
                pendencia(linha, "data_nascimento",
                          "Sem data de nascimento.")
            item["_data_nascimento"] = nascimento if isinstance(
                nascimento, date) else None
            if status is None:
                item["_status"] = True
                pendencia(linha, "status",
                          "Sem status: assumido ativo.")
            vencimento = _vencimento(
                linha.get("proximo_vencimento"))
            if vencimento == "invalida":
                erro(linha, "proximo_vencimento",
                     "Vencimento invalido: use data ou dia do mes.")
            if not vencimento:
                pendencia(linha, "proximo_vencimento",
                          "Sem proximo vencimento informado.")
            item["_vencimento"] = vencimento if isinstance(
                vencimento, date) else None
            divida = _decimal(linha.get("divida_aberta"))
            if divida == "invalido" or (
                    isinstance(divida, Decimal) and divida < 0):
                erro(linha, "divida_aberta",
                     "Divida aberta invalida.")
                divida = None
            item["_divida"] = divida if isinstance(
                divida, Decimal) else Decimal("0")

            # Plano: referencia, ou nome+valor cria plano novo.
            referencia_plano = _texto(linha.get("plano"))
            plano_resolvido = None
            if referencia_plano:
                plano_resolvido = referencias["plano"].get(
                    referencia_plano.lower()) or referencias[
                        "plano"].get(_chave(referencia_plano))
            valor_linha = _decimal(linha.get("valor_mensal"))
            if plano_resolvido is None and referencia_plano \
                    and isinstance(valor_linha, Decimal) \
                    and valor_linha > 0:
                plano_resolvido = {
                    "_criar_plano": True, "nome": referencia_plano,
                    "codigo_origem": _chave(referencia_plano),
                    "_valor": valor_linha, "_duracao": 1,
                    "_matricula": Decimal("0"), "_status": True,
                    "_existente": None, "_linha": linha["_linha"],
                    "tipo": "plano",
                }
                pendencia(linha, "plano",
                          f"Plano '{referencia_plano}' sera criado "
                          "com o valor da linha.")
            if plano_resolvido is None:
                erro(linha, "plano",
                     "Plano ausente ou nao encontrado: informe o "
                     "plano da aba planos ou nome e valor.")
            item["_plano_ref"] = plano_resolvido
            if plano_resolvido is not None and isinstance(
                    valor_linha, Decimal):
                valor_plano = plano_resolvido.get("_valor")
                if valor_plano is None and "valor_mensal" in \
                        plano_resolvido:
                    valor_plano = Decimal(
                        str(plano_resolvido["valor_mensal"]))
                if valor_plano is not None and \
                        valor_linha != valor_plano:
                    pendencia(
                        linha, "valor_mensal",
                        "Valor da linha difere do plano; vale o "
                        "valor do plano, um so em todas as telas.")

            # Instrutor: referencia ou unico candidato.
            referencia_instrutor = _texto(linha.get("instrutor"))
            instrutor_resolvido = None
            if referencia_instrutor:
                instrutor_resolvido = referencias["instrutor"].get(
                    referencia_instrutor.lower()) or referencias[
                        "instrutor"].get(_chave(referencia_instrutor))
                if instrutor_resolvido is None:
                    erro(linha, "instrutor",
                         "Instrutor nao encontrado na planilha nem "
                         "na academia.")
            elif len(instrutores_candidatos) == 1:
                instrutor_resolvido = instrutores_candidatos[0]
                pendencia(linha, "instrutor",
                          "Sem instrutor na linha: vinculado ao "
                          "unico instrutor da academia.")
            else:
                erro(linha, "instrutor",
                     "Instrutor ausente: informe o instrutor do "
                     "aluno.")
            item["_instrutor_ref"] = instrutor_resolvido

        # Duplicado contra a academia (outro registro).
        if item["_existente"] is None:
            _duplicado_contra_academia(
                item, existentes[tipo], erro)
        preparados.append(item)

    # Planos implicitos criados a partir de linhas de aluno.
    implicitos = {}
    for item in preparados:
        referencia = item.get("_plano_ref") or {}
        if referencia.get("_criar_plano"):
            chave = referencia["codigo_origem"]
            if chave in implicitos:
                item["_plano_ref"] = implicitos[chave]
            else:
                implicitos[chave] = referencia
                preparados.append(referencia)

    # Limite do plano SaaS: ativos atuais + novos ativos.
    limite = academia.limite_alunos_ativos
    if limite is not None:
        ativos_atuais = sum(
            1 for a in existentes["aluno"]
            if str(a.get("status")).strip().lower() in STATUS_ATIVO)
        novos_ativos = sum(
            1 for i in preparados
            if i["tipo"] == "aluno" and i["_existente"] is None
            and i.get("_status") is True)
        if ativos_atuais + novos_ativos > limite:
            erros.append({
                "linha": None, "tipo": "aluno", "campo": "limite",
                "nome": "",
                "mensagem": (
                    f"Limite do plano {academia.plano_saas} "
                    f"excedido: {ativos_atuais} ativos hoje + "
                    f"{novos_ativos} novos passaria de {limite}. "
                    "Faca upgrade ou importe em partes.")})

    resumo = {
        "linhas": len(linhas),
        "novos": sum(1 for i in preparados
                     if i["_existente"] is None),
        "ja_existentes": sum(1 for i in preparados
                             if i["_existente"] is not None),
        "erros": len(erros),
        "pendencias": len(pendencias),
        "por_tipo": {
            tipo: sum(1 for i in preparados if i["tipo"] == tipo)
            for tipo in ("instrutor", "plano", "aluno")},
    }
    return {"preparados": preparados, "erros": erros,
            "pendencias": pendencias, "resumo": resumo}

def _duplicado_contra_academia(item, existentes, erro):
    tipo = item["tipo"]
    comparacoes = []
    if tipo == "aluno":
        if _digitos(item.get("documento")):
            comparacoes.append(
                ("documento", _digitos(item["documento"]),
                 lambda v: _digitos(v)))
        if item.get("email"):
            comparacoes.append(
                ("email", item["email"].lower(),
                 lambda v: _texto(v).lower()))
        if len(_digitos(item.get("telefone"))) >= 10:
            comparacoes.append(
                ("telefone", _digitos(item["telefone"]),
                 lambda v: _digitos(v)))
    elif tipo == "instrutor":
        if item.get("email"):
            comparacoes.append(
                ("email", item["email"].lower(),
                 lambda v: _texto(v).lower()))
        if len(_digitos(item.get("telefone"))) >= 10:
            comparacoes.append(
                ("telefone", _digitos(item["telefone"]),
                 lambda v: _digitos(v)))
    elif tipo == "plano" and item.get("nome"):
        comparacoes.append(
            ("nome", _chave(item["nome"]), lambda v: _chave(v)))
    for campo, chave, normalizar in comparacoes:
        for existente in existentes:
            if normalizar(existente.get(campo)) == chave and chave:
                erro(item, campo,
                     f"Ja existe {tipo} com este {campo} nesta "
                     "academia. Use o codigo_origem dele para "
                     "reimportar sem duplicar.")
                break

def _email_placeholder(academia, item):
    base = "|".join([
        str(academia.pk), item.get("codigo_origem", ""),
        item.get("nome", ""), _digitos(item.get("telefone"))])
    resumo = hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
    return f"importado-{resumo}@pendente.erpway.local"

def _pendencias_do_item(pendencias, item):
    campos = []
    for pendencia in pendencias:
        if pendencia["linha"] == item.get("_linha") \
                and pendencia["tipo"] == item["tipo"] \
                and pendencia["campo"] not in campos:
            campos.append(pendencia["campo"])
    return campos
