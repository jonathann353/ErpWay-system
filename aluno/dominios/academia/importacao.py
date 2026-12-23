"""Importador assistido da academia (implantacao).

Planilha (CSV com coluna ``tipo`` ou XLSX com abas
instrutores/planos/alunos) entra sempre em duas etapas: previa
obrigatoria que nao grava nada e confirmacao que revalida com a
mesma funcao antes de gravar. A gravacao e transacional, em
lote rastreavel (``LoteImportacao``/``ItemImportacao``), com
``codigo_origem``/``lote_importacao_id``/``academia_id`` em cada
registro: reimportar a mesma planilha nao duplica. O arquivo
enviado e descartado apos o processamento; so o hash fica.

Academia que vem do papel usa o cadastro minimo (nome,
telefone, plano, valor, vencimento, status): o que falta vira
pendencia na fila de conferencia, nao erro que trava a virada.
Senha nunca e migrada: acesso nasce pelo convite de primeiro
acesso. Corte financeiro guarda a situacao inicial (proximo
vencimento, divida conhecida), sem inventar historico.
"""

import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import DatabaseError, connections, transaction
from django.db.models import FloatField
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.text import slugify

from ...models_espelho import (
    AlunoEspelho,
    AvaliacaoFisicaEspelho,
    InstrutorEspelho,
    PagamentoEspelho,
    PlanoEspelho,
    TreinoEspelho,
)
from ...models_plataforma import (
    AuditoriaPlataforma,
    ConferenciaCadastro,
    ItemImportacao,
    LoteImportacao,
)

TAMANHO_MAXIMO = 2 * 1024 * 1024
LINHAS_MAXIMAS = 5000
TABELAS_IMPORTACAO = (
    "plataforma_lote_importacao",
    "plataforma_item_importacao",
    "plataforma_conferencia_cadastro",
)

COLUNAS = (
    "tipo", "codigo_origem", "nome", "sobrenome", "email",
    "telefone", "documento", "data_nascimento", "sexo", "status",
    "plano", "instrutor", "valor_mensal", "matricula",
    "duracao_meses", "proximo_vencimento", "divida_aberta",
    "num_confef", "funcao", "data_admissao", "observacoes",
)

_ALIASES = {
    "cpf": "documento",
    "documento_cpf": "documento",
    "mensalidade": "valor_mensal",
    "valor": "valor_mensal",
    "vencimento": "proximo_vencimento",
    "dia_vencimento": "proximo_vencimento",
    "divida": "divida_aberta",
    "codigo": "codigo_origem",
    "id_origem": "codigo_origem",
    "confef": "num_confef",
    "cref": "num_confef",
    "nascimento": "data_nascimento",
    "admissao": "data_admissao",
    "plano_nome": "plano",
    "instrutor_nome": "instrutor",
}

_TIPOS = {
    "instrutor": "instrutor", "instrutores": "instrutor",
    "plano": "plano", "planos": "plano",
    "aluno": "aluno", "alunos": "aluno",
}

STATUS_ATIVO = {"ativo", "ativa", "true", "t", "1", "sim", "s"}
STATUS_INATIVO = {"inativo", "inativa", "false", "f", "0", "nao", "n"}


class ErroImportacao(ValueError):
    """Recusa explicada da importacao (nada gravado)."""


def alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def tabelas_disponiveis():
    """True somente com as tabelas da migration 0008 aplicadas."""
    try:
        conexao = connections[alias()]
        with conexao.cursor() as cursor:
            tabelas = set(
                conexao.introspection.table_names(cursor))
    except DatabaseError:
        return False
    return all(t in tabelas for t in TABELAS_IMPORTACAO)


def _sem_acento(texto):
    return "".join(
        c for c in unicodedata.normalize("NFKD", str(texto or ""))
        if not unicodedata.combining(c))


def _chave(texto):
    return re.sub(r"[^a-z0-9]+", "_",
                  _sem_acento(texto).strip().lower()).strip("_")


def _texto(valor):
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    texto = str(valor).strip()
    return "" if texto.lower() in ("none", "null", "nan") else texto


def _digitos(valor):
    return re.sub(r"\D", "", _texto(valor))


def modelo_csv():
    """Planilha modelo com exemplos dos tres tipos."""
    saida = io.StringIO()
    escritor = csv.DictWriter(saida, fieldnames=COLUNAS,
                              delimiter=";")
    escritor.writeheader()
    escritor.writerow({
        "tipo": "instrutor", "codigo_origem": "INST-1",
        "nome": "Igor Exemplo", "email": "igor@exemplo.com",
        "telefone": "51999990001", "status": "ativo",
        "num_confef": "12345-G/RS", "funcao": "Musculacao",
    })
    escritor.writerow({
        "tipo": "plano", "codigo_origem": "PLANO-MENSAL",
        "nome": "Mensal", "valor_mensal": "149,90",
        "duracao_meses": "1",
    })
    escritor.writerow({
        "tipo": "aluno", "codigo_origem": "ALU-1",
        "nome": "Maria", "sobrenome": "Exemplo",
        "email": "maria@exemplo.com", "telefone": "51999990002",
        "documento": "", "status": "ativo", "plano": "PLANO-MENSAL",
        "instrutor": "INST-1", "proximo_vencimento": "10",
        "divida_aberta": "0",
    })
    return saida.getvalue()


def ler_arquivo(arquivo):
    """Le CSV/XLSX enviado e devolve (linhas, hash). Sem guardar.

    ``linhas``: lista de dicts normalizados com ``_linha`` (numero
    na planilha) e ``tipo``. Limites de tamanho/linhas e formato
    recusado levantam ``ErroImportacao`` antes de qualquer
    validacao de conteudo.
    """
    conteudo = arquivo.read()
    if len(conteudo) > TAMANHO_MAXIMO:
        raise ErroImportacao(
            "Arquivo maior que 2 MB. Divida a planilha e tente "
            "de novo.")
    if not conteudo:
        raise ErroImportacao("Arquivo vazio.")
    arquivo_hash = hashlib.sha256(conteudo).hexdigest()
    nome = (getattr(arquivo, "name", "") or "").lower()
    if nome.endswith(".xlsx") or conteudo[:2] == b"PK":
        linhas = _ler_xlsx(conteudo)
    elif nome.endswith((".csv", ".txt")) or b";" in conteudo[:2048] \
            or b"," in conteudo[:2048]:
        linhas = _ler_csv(conteudo)
    else:
        raise ErroImportacao(
            "Formato nao reconhecido. Envie a planilha modelo "
            "em CSV ou um XLSX com abas instrutores, planos e "
            "alunos.")
    if len(linhas) > LINHAS_MAXIMAS:
        raise ErroImportacao(
            f"Planilha com mais de {LINHAS_MAXIMAS} linhas. "
            "Divida em lotes menores.")
    if not linhas:
        raise ErroImportacao(
            "Nenhuma linha de instrutor, plano ou aluno encontrada "
            "na planilha.")
    return linhas, arquivo_hash


def _normalizar_linha(bruta, numero, tipo_padrao=""):
    linha = {"_linha": numero}
    for coluna, valor in (bruta or {}).items():
        chave = _ALIASES.get(_chave(coluna), _chave(coluna))
        if chave in COLUNAS:
            linha[chave] = _texto(valor)
    tipo = _TIPOS.get(_chave(linha.get("tipo") or tipo_padrao), "")
    linha["tipo"] = tipo
    return linha


def _ler_csv(conteudo):
    texto = None
    for codificacao in ("utf-8-sig", "latin-1"):
        try:
            texto = conteudo.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    if texto is None:
        raise ErroImportacao("Nao foi possivel ler o CSV.")
    primeira = texto.splitlines()[0] if texto.splitlines() else ""
    delimitador = ";" if primeira.count(";") >= primeira.count(",") \
        else ","
    leitor = csv.DictReader(io.StringIO(texto),
                            delimiter=delimitador)
    if not leitor.fieldnames:
        raise ErroImportacao("CSV sem cabecalho.")
    linhas = []
    for numero, bruta in enumerate(leitor, start=2):
        if not any(_texto(v) for v in (bruta or {}).values()):
            continue
        linhas.append(_normalizar_linha(bruta, numero))
    return linhas


def _ler_xlsx(conteudo):
    try:
        from openpyxl import load_workbook
    except ImportError as erro:
        raise ErroImportacao(
            "Leitura de XLSX indisponivel neste ambiente; "
            "exporte a planilha como CSV.") from erro
    try:
        livro = load_workbook(io.BytesIO(conteudo), read_only=True,
                              data_only=True)
    except Exception as erro:
        raise ErroImportacao(
            "Nao foi possivel abrir o XLSX.") from erro
    linhas = []
    try:
        for aba in livro.worksheets:
            tipo_padrao = _TIPOS.get(_chave(aba.title), "")
            registros = aba.iter_rows(values_only=True)
            cabecalho = next(registros, None)
            if not cabecalho:
                continue
            for numero, valores in enumerate(registros, start=2):
                if valores is None or not any(
                        _texto(v) for v in valores):
                    continue
                bruta = dict(zip(cabecalho, valores))
                linha = _normalizar_linha(bruta, numero, tipo_padrao)
                if linha["tipo"]:
                    linhas.append(linha)
                if len(linhas) > LINHAS_MAXIMAS:
                    break
    finally:
        livro.close()
    return linhas


def _decimal(valor):
    texto = _texto(valor).replace("R$", "").strip()
    if not texto:
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return Decimal(texto)
    except InvalidOperation:
        return "invalido"


def _data(valor):
    texto = _texto(valor)
    if not texto:
        return None
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            from datetime import datetime
            return datetime.strptime(texto[:10], formato).date()
        except ValueError:
            continue
    return "invalida"


def _vencimento(valor, hoje=None):
    """Data ou dia do mes (papel) -> proxima data de vencimento."""
    texto = _texto(valor)
    if not texto:
        return None
    if texto.isdigit() and 1 <= int(texto) <= 31:
        hoje = hoje or timezone.localdate()
        dia = int(texto)
        ano, mes = hoje.year, hoje.month
        for _ in range(2):
            ultimo = (date(ano + (mes == 12), mes % 12 + 1, 1)
                      - timedelta(days=1)).day
            candidata = date(ano, mes, min(dia, ultimo))
            if candidata >= hoje:
                return candidata
            mes += 1
            if mes == 13:
                ano, mes = ano + 1, 1
    return _data(texto)


def _cpf_valido(documento):
    if len(documento) != 11 or len(set(documento)) == 1:
        return False
    for posicao in (9, 10):
        soma = sum(int(documento[i]) * (posicao + 1 - i)
                   for i in range(posicao))
        digito = (soma * 10) % 11 % 10
        if digito != int(documento[posicao]):
            return False
    return True


def _email_valido(email):
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email or ""))


def _status(valor):
    chave = _chave(valor)
    if not chave:
        return None
    if chave in STATUS_ATIVO:
        return True
    if chave in STATUS_INATIVO:
        return False
    return "invalido"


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


def importar(academia, linhas, arquivo_hash, nome_arquivo, ator,
             ator_rotulo=""):
    """Grava o lote validado, transacional. Devolve o lote."""
    if academia.somente_leitura:
        raise ErroImportacao(
            "Periodo de teste encerrado: a academia esta "
            "somente leitura e nao importa ate assinar.")
    if not academia.operante:
        raise ErroImportacao("Academia suspensa ou cancelada.")
    if not tabelas_disponiveis():
        raise ErroImportacao(
            "Importacao aguardando a migration 0008 ser aplicada "
            "no passo de migrations.")
    previa = validar(academia, linhas)
    if previa["erros"]:
        raise ErroImportacao(
            "A planilha tem erros; corrija e faca a previa de "
            "novo. Nada foi gravado.")
    preparados = previa["preparados"]
    uso = alias()
    with transaction.atomic(using=uso):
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
                    registrar(item, cod,
                              ItemImportacao.Acao.EXISTENTE,
                              _dados_iniciais(item))
                    continue
                cod = _criar_registro(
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
        registro = InstrutorEspelho.objects.using(uso).create(
            nome=item["nome"][:100],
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
    for item in lote.itens.all():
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
    if lote.status == LoteImportacao.Status.DESFEITO:
        raise ErroImportacao("Este lote ja foi desfeito.")
    movimentos = _movimentacoes(academia, lote, uso)
    if movimentos:
        detalhe = ", ".join(
            f"{nome}: {qtd}" for nome, qtd in movimentos.items())
        raise ErroImportacao(
            "Nao da para desfazer: registros do lote ja tem "
            f"movimentacao propria ({detalhe}). Corrija registro "
            "a registro, com auditoria.")
    itens = list(lote.itens.filter(
        acao=ItemImportacao.Acao.CRIADO))
    with transaction.atomic(using=uso):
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
