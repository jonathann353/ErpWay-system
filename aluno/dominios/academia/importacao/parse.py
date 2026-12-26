"""Leitura e normalizacao da planilha (CSV/XLSX), sem gravar nada."""

from .base import *  # noqa: F401,F403
from .base import ErroImportacao, _chave, _texto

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
    # M06: le com teto, nunca o arquivo inteiro sem limite.
    conteudo = arquivo.read(TAMANHO_MAXIMO + 1)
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
    if len(leitor.fieldnames) > 64:
        raise ErroImportacao("CSV com colunas demais.")
    linhas = []
    for numero, bruta in enumerate(leitor, start=2):
        if not any(_texto(v) for v in (bruta or {}).values()):
            continue
        if any(len(_texto(v)) > 2000
               for v in (bruta or {}).values()):
            raise ErroImportacao(
                "Celula grande demais na planilha.")
        linhas.append(_normalizar_linha(bruta, numero))
        if len(linhas) > LINHAS_MAXIMAS:
            break
    return linhas

def _conferir_zip_xlsx(conteudo):
    """Teto de descompactacao: XLSX e um ZIP (zip bomb)."""
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as pacote:
            infos = pacote.infolist()
    except Exception as erro:
        raise ErroImportacao(
            "Nao foi possivel abrir o XLSX.") from erro
    if len(infos) > 200:
        raise ErroImportacao("XLSX com arquivos demais.")
    total = sum(info.file_size for info in infos)
    if total > 20 * 1024 * 1024:
        raise ErroImportacao(
            "XLSX descompactado grande demais. Divida a "
            "planilha e tente de novo.")
    for info in infos:
        if info.compress_size and \
                info.file_size / info.compress_size > 200:
            raise ErroImportacao(
                "XLSX com compressao suspeita recusado.")


def _ler_xlsx(conteudo):
    _conferir_zip_xlsx(conteudo)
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
