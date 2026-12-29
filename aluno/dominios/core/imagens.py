"""Foto de perfil e logo da academia (migration 0013).

Os bytes otimizados moram em ``plataforma_imagem``
(``ImagemArmazenada``), fora das tabelas de dominio: lista
nenhuma carrega bytea (metadados via ``values()`` sem o campo
``dados``) e nenhuma consulta existente quebra antes da 0013.
Sem a tabela, foto/logo nao aparecem (fallback iniciais/W e a
foto legada por URL do aluno) e upload/remocao sao recusados
com aviso honesto -- nada e gravado pela metade.

Processamento na entrada, sempre no servidor: tipo conferido
pela assinatura do arquivo (magic) e pelo formato que o Pillow
le, tamanho e dimensoes limitados, EXIF removido pela
re-codificacao, foto com recorte central quadrado (ate 512px,
JPEG) e logo com proporcao/transparencia preservadas (ate
1024px, PNG). O arquivo original nunca e guardado.
"""

import hashlib
import html
import io
import logging
import time
from email.mime.image import MIMEImage

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import DatabaseError, connections
from django.urls import reverse

from ...models_plataforma import ImagemArmazenada
from . import schema

logger = logging.getLogger(__name__)

TABELA = "plataforma_imagem"
MENSAGEM_AGUARDA_0013 = (
    "Foto e logo aguardam a migration 0013 ser aplicada no "
    "passo de migrations. Nada foi gravado; tente de novo "
    "depois de aplicar.")
TAMANHO_MAXIMO = 15 * 1024 * 1024
DIMENSAO_MINIMA = 64
DIMENSAO_MAXIMA = 12000
PIXELS_MAXIMOS = 80_000_000
FOTO_LADO = 512
LOGO_LADO = 1024

TIPO_POR_PAPEL = {
    "aluno": ImagemArmazenada.Tipo.FOTO_ALUNO,
    "instrutor": ImagemArmazenada.Tipo.FOTO_INSTRUTOR,
    "admin": ImagemArmazenada.Tipo.FOTO_ADMIN,
}
PAPEL_POR_TIPO = {tipo: papel for papel, tipo in TIPO_POR_PAPEL.items()}

_disponivel_cache = {}


class ErroImagem(ValueError):
    pass


def alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def disponivel():
    """True somente com a tabela da migration 0013 confirmada.

    Presença confirmada fica em cache por processo. Ausência e
    falha transitória valem só por poucos segundos: aplicar a
    0013 com o servidor no ar libera foto/logo sem reiniciar, e
    uma falha de conexão nunca vira "migration ausente" definitiva.
    """
    chave = alias()
    guardado = _disponivel_cache.get(chave)
    if guardado is not None:
        valor, expira_em = guardado
        if valor or time.monotonic() < expira_em:
            return valor
    try:
        estado = schema.estado_tabelas(chave, (TABELA,))
    except Exception:
        # Banco proibido num teste unitario nao envenena o processo.
        return False
    valor = estado == schema.DISPONIVEL
    _disponivel_cache[chave] = (
        valor, time.monotonic() + (0 if valor else 5))
    return valor


def _exigir_disponivel():
    if not disponivel():
        raise ErroImagem(MENSAGEM_AGUARDA_0013)


# --- Processamento do upload -------------------------------------

_FORMATOS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


def _formato_pela_assinatura(cabecalho):
    if cabecalho[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if cabecalho[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if cabecalho[:4] == b"RIFF" and cabecalho[8:12] == b"WEBP":
        return "WEBP"
    return None


def _ler_upload(arquivo):
    if arquivo is None:
        raise ErroImagem("Escolha uma imagem para enviar.")
    tamanho = getattr(arquivo, "size", None)
    if tamanho is not None and tamanho > TAMANHO_MAXIMO:
        raise ErroImagem(
            "Imagem maior que 15 MB. Envie uma foto ou logo menor.")
    try:
        arquivo.seek(0)
    except Exception:
        pass
    bruto = arquivo.read(TAMANHO_MAXIMO + 1)
    if not bruto:
        raise ErroImagem("O arquivo enviado esta vazio.")
    if len(bruto) > TAMANHO_MAXIMO:
        raise ErroImagem(
            "Imagem maior que 15 MB. Envie uma foto ou logo menor.")
    return bruto


def _abrir_validado(bruto):
    """Pillow le o que a assinatura promete; senao recusa."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    assinatura = _formato_pela_assinatura(bruto[:16])
    if assinatura is None:
        raise ErroImagem(
            "Formato nao aceito. Envie imagem JPEG, PNG ou WebP.")
    try:
        with Image.open(io.BytesIO(bruto)) as imagem:
            formato = imagem.format
            largura, altura = imagem.size
            if formato != assinatura or formato not in _FORMATOS:
                raise ErroImagem(
                    "O conteudo do arquivo nao corresponde a uma "
                    "imagem JPEG, PNG ou WebP valida.")
            if largura < DIMENSAO_MINIMA or altura < DIMENSAO_MINIMA:
                raise ErroImagem(
                    f"Imagem pequena demais: minimo de "
                    f"{DIMENSAO_MINIMA}x{DIMENSAO_MINIMA} pixels.")
            if largura > DIMENSAO_MAXIMA or altura > DIMENSAO_MAXIMA \
                    or largura * altura > PIXELS_MAXIMOS:
                raise ErroImagem(
                    "Imagem grande demais nas dimensoes. Envie uma "
                    "versao menor.")
            # Animado (WebP): vale o primeiro quadro.
            if getattr(imagem, "is_animated", False):
                imagem.seek(0)
            imagem.draft("RGB", (2048, 2048))
            imagem.load()
            # Orientacao do EXIF aplicada e metadados descartados:
            # a copia re-codificada nao carrega EXIF/GPS.
            limpa = ImageOps.exif_transpose(imagem).copy()
    except ErroImagem:
        raise
    except (UnidentifiedImageError, OSError, ValueError,
            SyntaxError):
        raise ErroImagem(
            "Nao foi possivel ler essa imagem. Envie um arquivo "
            "JPEG, PNG ou WebP valido.")
    return limpa


def _resultado(dados, mime, largura, altura):
    return {
        "dados": dados,
        "mime": mime,
        "largura": largura,
        "altura": altura,
        "tamanho_bytes": len(dados),
        "hash_sha256": hashlib.sha256(dados).hexdigest(),
    }


def processar_foto(arquivo):
    """Foto quadrada JPEG ate 512px, sem EXIF."""
    from PIL import Image

    imagem = _abrir_validado(_ler_upload(arquivo))
    if imagem.mode in ("RGBA", "LA", "P"):
        rgba = imagem.convert("RGBA")
        fundo = Image.new("RGBA", rgba.size, (23, 23, 27, 255))
        fundo.alpha_composite(rgba)
        imagem = fundo.convert("RGB")
    else:
        imagem = imagem.convert("RGB")
    lado = min(imagem.size)
    esquerda = (imagem.width - lado) // 2
    topo = (imagem.height - lado) // 2
    imagem = imagem.crop(
        (esquerda, topo, esquerda + lado, topo + lado))
    if lado > FOTO_LADO:
        imagem = imagem.resize(
            (FOTO_LADO, FOTO_LADO), Image.LANCZOS)
    saida = io.BytesIO()
    imagem.save(saida, format="JPEG", quality=85, optimize=True)
    return _resultado(saida.getvalue(), "image/jpeg",
                      imagem.width, imagem.height)


def processar_logo(arquivo):
    """Logo PNG ate 1024px, proporcao e transparencia intactas."""
    from PIL import Image

    imagem = _abrir_validado(_ler_upload(arquivo))
    if imagem.mode not in ("RGBA", "LA", "RGB", "L"):
        imagem = imagem.convert("RGBA")
    if max(imagem.size) > LOGO_LADO:
        imagem.thumbnail((LOGO_LADO, LOGO_LADO), Image.LANCZOS)
    saida = io.BytesIO()
    imagem.save(saida, format="PNG", optimize=True)
    return _resultado(saida.getvalue(), "image/png",
                      imagem.width, imagem.height)


# --- Gravacao, remocao e leitura ---------------------------------

def salvar(academia_id, tipo, cod_registro, processada):
    _exigir_disponivel()
    if not academia_id:
        raise ErroImagem(
            "Foto e logo sao da academia vinculada; sua sessao "
            "atual nao tem academia.")
    try:
        registro, _criada = ImagemArmazenada.objects.using(
                alias()).update_or_create(
                academia_id=academia_id, tipo=tipo,
                cod_registro=cod_registro,
                defaults={
                    "dados": processada["dados"],
                    "mime": processada["mime"],
                    "largura": processada["largura"],
                    "altura": processada["altura"],
                    "tamanho_bytes": processada["tamanho_bytes"],
                    "hash_sha256": processada["hash_sha256"],
                })
    except DatabaseError:
        logger.exception("Falha ao gravar imagem")
        raise ErroImagem(
            "Nao foi possivel salvar a foto agora. "
            "Tente de novo em alguns instantes.")
    return registro


def remover(academia_id, tipo, cod_registro):
    """Remove a imagem; True se havia uma. Pre-0013 recusa."""
    _exigir_disponivel()
    try:
        apagadas, _detalhe = ImagemArmazenada.objects.using(
            alias()).filter(
                academia_id=academia_id, tipo=tipo,
                cod_registro=cod_registro).delete()
    except DatabaseError:
        logger.exception("Falha ao remover imagem")
        raise ErroImagem(
            "Nao foi possivel remover a foto agora. "
            "Tente de novo em alguns instantes.")
    return bool(apagadas)


def remover_sem_aviso(academia_id, tipo, cod_registro):
    """Remocao interna (LGPD): sem tabela, nada a remover."""
    if not disponivel() or not academia_id:
        return False
    try:
        apagadas, _detalhe = ImagemArmazenada.objects.using(
            alias()).filter(
                academia_id=academia_id, tipo=tipo,
                cod_registro=cod_registro).delete()
        return bool(apagadas)
    except DatabaseError:
        return False


_CAMPOS_METADADOS = (
    "tipo", "cod_registro", "mime", "largura", "altura",
    "tamanho_bytes", "hash_sha256", "atualizado_em")


def _metadado_publico(linha):
    if not linha:
        return None
    return {
        "presente": True,
        "tipo": linha["tipo"],
        "mime": linha["mime"],
        "largura": linha["largura"],
        "altura": linha["altura"],
        "tamanho_bytes": linha["tamanho_bytes"],
        "hash_sha256": linha["hash_sha256"],
        "atualizada_em": (
            linha["atualizado_em"].isoformat()
            if hasattr(linha["atualizado_em"], "isoformat")
            else linha["atualizado_em"]),
    }


def metadado(academia_id, tipo, cod_registro):
    """Metadados (sem bytes) de uma imagem, ou None."""
    if not disponivel() or not academia_id:
        return None
    try:
        linha = (ImagemArmazenada.objects.using(alias())
                 .filter(academia_id=academia_id, tipo=tipo,
                         cod_registro=cod_registro)
                 .values(*_CAMPOS_METADADOS).first())
    except Exception:
        return None
    return _metadado_publico(linha)


def metadados_da_academia(academia_id):
    """Todos os metadados da academia (exportacao, sem bytes)."""
    if not disponivel() or not academia_id:
        return []
    try:
        linhas = list(ImagemArmazenada.objects.using(alias())
                      .filter(academia_id=academia_id)
                      .values(*_CAMPOS_METADADOS))
    except Exception:
        return []
    resultado = []
    for linha in linhas:
        item = _metadado_publico(linha)
        item["cod_registro"] = linha["cod_registro"]
        resultado.append(item)
    return resultado


def _versao(hash_sha256):
    return (hash_sha256 or "")[:12]


def url_logo(academia_id, hash_sha256=""):
    url = reverse("imagem_logo", args=[academia_id])
    versao = _versao(hash_sha256)
    return f"{url}?v={versao}" if versao else url


def url_foto(papel, cod_registro, hash_sha256=""):
    url = reverse("imagem_foto", args=[papel, cod_registro])
    versao = _versao(hash_sha256)
    return f"{url}?v={versao}" if versao else url


def mapa_urls(academia_id):
    """{(papel, codigo): url, 'logo': url} so com metadados.

    Uma consulta por tela, sem o campo ``dados``: a lista monta
    a URL versionada pelo hash e os bytes so saem na rota da
    imagem, autenticada e isolada por tenant.
    """
    if not disponivel() or not academia_id:
        return {}
    try:
        linhas = (ImagemArmazenada.objects.using(alias())
                  .filter(academia_id=academia_id)
                  .values("tipo", "cod_registro", "hash_sha256"))
        mapa = {}
        for linha in linhas:
            if linha["tipo"] == ImagemArmazenada.Tipo.LOGO:
                mapa["logo"] = url_logo(
                    academia_id, linha["hash_sha256"])
            else:
                papel = PAPEL_POR_TIPO.get(linha["tipo"])
                if papel and linha["cod_registro"] is not None:
                    mapa[(papel, linha["cod_registro"])] = url_foto(
                        papel, linha["cod_registro"],
                        linha["hash_sha256"])
        return mapa
    except Exception:
        return {}


def url_logo_dono(academia_id, hash_sha256=""):
    url = reverse("dono_academia_logo", args=[academia_id])
    versao = _versao(hash_sha256)
    return f"{url}?v={versao}" if versao else url


def urls_da_sessao(academia_id, papel, codigo):
    """(logo_url, minha_foto_url) numa consulta de metadados."""
    if not disponivel() or not academia_id:
        return "", ""
    from django.db.models import Q

    condicao = Q(tipo=ImagemArmazenada.Tipo.LOGO)
    tipo = TIPO_POR_PAPEL.get(papel)
    if tipo and codigo:
        condicao |= Q(tipo=tipo, cod_registro=codigo)
    try:
        linhas = (ImagemArmazenada.objects.using(alias())
                  .filter(academia_id=academia_id)
                  .filter(condicao)
                  .values("tipo", "cod_registro", "hash_sha256"))
        logo_url = minha_url = ""
        for linha in linhas:
            if linha["tipo"] == ImagemArmazenada.Tipo.LOGO:
                logo_url = url_logo(academia_id, linha["hash_sha256"])
            else:
                minha_url = url_foto(
                    papel, codigo, linha["hash_sha256"])
        return logo_url, minha_url
    except DatabaseError:
        return "", ""


def mapa_urls_das_academias(academia_ids):
    """{academia_id: url do logo} para a lista do dono.

    A rota e a da area do dono (/dono/...): a sessao do dono nao
    abre as rotas da academia, e vice-versa.
    """
    ids = [i for i in dict.fromkeys(academia_ids or []) if i]
    if not disponivel() or not ids:
        return {}
    try:
        linhas = (ImagemArmazenada.objects.using(alias())
                  .filter(academia_id__in=ids,
                          tipo=ImagemArmazenada.Tipo.LOGO)
                  .values("academia_id", "hash_sha256"))
        return {
            linha["academia_id"]: url_logo_dono(
                linha["academia_id"], linha["hash_sha256"])
            for linha in linhas}
    except Exception:
        return {}


def aplicar_fotos(registros, papel, academia_id, campo_codigo):
    """Foto nova manda; sem ela, vale a legada ja em foto_url."""
    mapa = mapa_urls(academia_id)
    for registro in registros or []:
        if not isinstance(registro, dict):
            continue
        codigo = registro.get(campo_codigo)
        try:
            codigo = int(codigo)
        except (TypeError, ValueError):
            continue
        url = mapa.get((papel, codigo))
        if url:
            registro["foto_url"] = url
    return mapa


def bytes_imagem(academia_id, tipo, cod_registro):
    """(bytes, mime, hash) de uma imagem, ou None.

    Unico caminho que le o campo ``dados``: rota autenticada,
    PDF e e-mail com logo inline.
    """
    if not disponivel() or not academia_id:
        return None
    try:
        linha = (ImagemArmazenada.objects.using(alias())
                 .filter(academia_id=academia_id, tipo=tipo,
                         cod_registro=cod_registro)
                 .values("dados", "mime", "hash_sha256").first())
    except Exception:
        return None
    if not linha or not linha["dados"]:
        return None
    return bytes(linha["dados"]), linha["mime"], linha["hash_sha256"]


def logo_bytes(academia_id):
    return bytes_imagem(
        academia_id, ImagemArmazenada.Tipo.LOGO, None)


# --- E-mail HTML com logo inline (CID) ----------------------------

def _html_do_texto(texto, academia_nome="", com_logo=False):
    """HTML alternativo do mesmo texto, escapado, sem link novo."""
    limpo = (texto or "").replace("\\n", "\n")
    paragrafos = []
    for bloco in limpo.strip().split("\n\n"):
        linhas = [html.escape(linha) for linha in bloco.split("\n")]
        paragrafos.append(
            "<p style=\"margin:0 0 14px;line-height:1.55\">"
            + "<br>".join(linhas) + "</p>")
    cabecalho = ""
    if com_logo:
        cabecalho = (
            "<p style=\"margin:0 0 16px\">"
            "<img src=\"cid:logo-academia\" alt=\""
            + html.escape(academia_nome or "Logo da academia")
            + "\" style=\"max-height:64px;max-width:220px\"></p>")
    elif academia_nome:
        cabecalho = (
            "<p style=\"margin:0 0 16px;font-weight:700\">"
            + html.escape(academia_nome) + "</p>")
    return (
        "<div style=\"font-family:Arial,sans-serif;color:#17171b;"
        "font-size:15px\">" + cabecalho + "".join(paragrafos)
        + "</div>")


def enviar_email(subject, message, from_email, recipient_list,
                 fail_silently=False, academia_id=None,
                 academia_nome=""):
    """send_mail com alternativa HTML e logo inline por CID.

    O texto puro vai exatamente como antes; o HTML e o mesmo
    conteudo com a logo da academia anexada inline quando ela
    existe (rota publica de logo nao existe). Sem logo, o HTML
    leva so o nome da academia. Retorna quantos e-mails sairam,
    como o ``send_mail`` do Django.
    """
    logo = logo_bytes(academia_id) if academia_id else None
    email = EmailMultiAlternatives(
        subject=subject, body=message, from_email=from_email,
        to=list(recipient_list or []))
    email.attach_alternative(
        _html_do_texto(message, academia_nome,
                       com_logo=bool(logo)),
        "text/html")
    if logo:
        dados, mime, _hash = logo
        anexo = MIMEImage(dados, _subtype=mime.split("/")[-1])
        anexo.add_header("Content-ID", "<logo-academia>")
        anexo.add_header(
            "Content-Disposition", "inline",
            filename="logo-academia.png")
        email.attach(anexo)
    return email.send(fail_silently=fail_silently)
