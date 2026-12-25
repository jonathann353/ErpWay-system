"""Rotas de imagem: foto e logo so para quem pode ver.

Nenhuma imagem e publica: logo sai para a sessao da propria
academia, para o dono na area dele (rota /dono/...) ou para
quem tem convite valido daquela academia; foto sai para o
proprio titular, para o admin da mesma academia e nos vinculos
que as telas ja mostram (instrutor ve aluno dele, aluno ve o
instrutor dele). Outra academia responde 404, sem confirmar
que a imagem existe. Cache privado com ETag pelo hash.
"""

from django.http import HttpResponse, HttpResponseNotFound
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ...models_plataforma import (
    ConviteAcademia,
    ConvitePrimeiroAcesso,
    ImagemArmazenada,
)
from . import base, imagens


def _resposta_imagem(request, achado):
    if not achado:
        return HttpResponseNotFound("Imagem nao encontrada.")
    dados, mime, hash_sha256 = achado
    etag = f'"{hash_sha256}"'
    if request.headers.get("If-None-Match") == etag:
        resposta = HttpResponse(status=304)
    else:
        resposta = HttpResponse(dados, content_type=mime)
    resposta["ETag"] = etag
    resposta["Cache-Control"] = "private, max-age=3600"
    resposta["X-Content-Type-Options"] = "nosniff"
    resposta["Content-Disposition"] = "inline"
    return resposta


@require_GET
def logo_academia(request, academia_id):
    """Logo para a sessao da propria academia, somente dela."""
    papel = request.session.get("papel")
    if papel not in ("admin", "instrutor", "aluno") \
            or request.session.get("academia_id") != academia_id:
        return HttpResponseNotFound("Imagem nao encontrada.")
    return _resposta_imagem(
        request, imagens.logo_bytes(academia_id))


@require_GET
def foto_pessoa(request, papel, codigo):
    sessao_papel = request.session.get("papel")
    academia_id = request.session.get("academia_id")
    if papel not in imagens.TIPO_POR_PAPEL or not academia_id:
        return HttpResponseNotFound("Imagem nao encontrada.")
    permitido = False
    if papel == "admin":
        # Foto do responsavel: so ele mesmo ve pela rota.
        permitido = (
            sessao_papel == "admin"
            and request.session.get("user_id") == codigo)
    elif sessao_papel == "admin":
        permitido = True
    elif papel == "aluno" and sessao_papel == "aluno":
        permitido = request.session.get("cod_aluno") == codigo
    elif papel == "aluno" and sessao_papel == "instrutor":
        permitido = base.aluno_do_instrutor(request, codigo)
    elif papel == "instrutor" and sessao_papel == "instrutor":
        permitido = request.session.get("cod_instrutor") == codigo
    elif papel == "instrutor" and sessao_papel == "aluno":
        linha = base._linha(
            "aluno", "cod_aluno",
            request.session.get("cod_aluno"))
        dono = linha.get("Cod_instrutor")
        try:
            permitido = dono is not None and int(dono) == int(codigo)
        except (TypeError, ValueError):
            permitido = dono == codigo
    if not permitido:
        return HttpResponseNotFound("Imagem nao encontrada.")
    # A busca e sempre na academia da sessao: codigo de outra
    # academia nao encontra imagem aqui (404, sem vazamento).
    return _resposta_imagem(request, imagens.bytes_imagem(
        academia_id, imagens.TIPO_POR_PAPEL[papel], codigo))


@require_GET
@never_cache
def convite_logo(request, token):
    """Logo para quem tem convite valido do responsavel."""
    convite = ConviteAcademia.por_token(token)
    if convite is None or not convite.esta_valido():
        return HttpResponseNotFound("Imagem nao encontrada.")
    return _resposta_imagem(
        request, imagens.logo_bytes(convite.academia_id))


@require_GET
@never_cache
def convite_primeiro_acesso_logo(request, token):
    """Logo para quem tem convite valido de aluno/instrutor."""
    convite = ConvitePrimeiroAcesso.por_token(token)
    if convite is None or not convite.esta_valido() \
            or not convite.academia_id:
        return HttpResponseNotFound("Imagem nao encontrada.")
    return _resposta_imagem(
        request, imagens.logo_bytes(convite.academia_id))
