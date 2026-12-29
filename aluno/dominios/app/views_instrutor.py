"""API do app WayGym para o instrutor.

Mesmas regras do web, sem sessao de navegador e sem
impersonacao: o instrutor age na area dele, so nos alunos
vinculados a ele, sem documento/CPF e sem financeiro/
mensalidade em nenhum payload. Montar treino (catalogo com
GIFs), avaliacao (altura fixa da primeira, meta/observacoes
pre-preenchidas e editaveis) e presenca da aula experimental
reaproveitam os servicos do web, que conferem vinculo,
tenant, validade e notificacoes no servidor.
"""

import logging

from django.http import HttpResponse

from ..academia import onboarding, servicos_importacao
from ..academia import servicos as academia_servicos
from ..academia import servicos_telas
from ..core import base, imagens, servicos_notificacoes
from ..contas import servicos as contas_servicos
from ..core.base import limpar_none, nome_completo, status_bool, status_texto
from ..core.servicos import ErroDominio
from ..treinos import servicos as treinos_servicos
from .views import (
    _avaliacao_json, _avaliacoes_json, _cadastro_json,
    _com_instrutor, _conferencia_json, _contexto_instrutor,
    _corpo, _erro, _exportar_dados, _metodo,
    _notificacoes_json, _push_aparelho, _resposta, _salvar_cadastro,
    _serializar, _solicitar_exclusao, _treino_json,
)

logger = logging.getLogger(__name__)


def _foto_instrutor_url(claims):
    academia_id = claims.get("academia_id")
    if academia_id:
        meta = imagens.metadado(
            academia_id, imagens.TIPO_POR_PAPEL["instrutor"],
            claims["cod_instrutor"])
        if meta:
            versao = (meta.get("hash_sha256") or "")[:12]
            return f"/api/app/v1/instrutor/eu/foto/?v={versao}"
    return ""


def _aluno_json(aluno, base_avaliacao=None):
    """Aluno do instrutor: sem documento, sem financeiro.

    Contato entra (instrutor ajusta telefone/e-mail do aluno
    dele no web); plano/mensalidade/pagamento nao entram.
    """
    foto = limpar_none(aluno.get("foto_url"))
    return _serializar({
        "cod_aluno": aluno.get("cod_aluno"),
        "nome": aluno.get("nome_completo")
        or limpar_none(aluno.get("nome")),
        "status": aluno.get("status") or "",
        "email": limpar_none(aluno.get("email")),
        "telefone": limpar_none(aluno.get("telefone")),
        "objetivo": limpar_none(aluno.get("objetivo")),
        "foto_url": foto if foto.startswith("https://") else "",
        "treino_validade": aluno.get("treino_validade") or "",
        "avaliacao_base": base_avaliacao or None,
    })


def _aula_json(detalhe):
    return _serializar({
        "id": detalhe.get("id"),
        "nome": detalhe.get("nome") or "",
        "email": detalhe.get("email") or "",
        "telefone": detalhe.get("telefone") or "",
        "tipo_label": detalhe.get("tipo_label") or "",
        "data_br": detalhe.get("data_br") or "",
        "hora_curta": detalhe.get("hora_curta") or "",
        "objetivo": detalhe.get("objetivo") or "",
        "observacoes": detalhe.get("observacoes") or "",
        "status_key": detalhe.get("status_key") or "agendada",
        "status_label": detalhe.get("status_label") or "",
        # Nome do plano de interesse nao e financeiro do aluno;
        # valor nunca vai para o instrutor.
        "plano_nome": detalhe.get("plano_nome") or "",
    })


def _dashboard(claims):
    return servicos_telas.dados_dashboard_instrutor(
        claims["cod_instrutor"],
        nome_reserva=claims.get("nome") or "",
        academia_id=claims.get("academia_id"))


def _inicio_json(claims, tela, notificacoes):
    bases = tela.get("avaliacao_base_por_aluno") or {}
    alunos = [
        _aluno_json(aluno, bases.get(str(aluno.get("cod_aluno"))))
        for aluno in tela.get("alunos") or []
    ]
    return {
        "instrutor": {
            "cod_instrutor": claims["cod_instrutor"],
            "nome": tela.get("instrutor_nome")
            or claims.get("nome") or "",
            "academia_nome": claims.get("academia_nome") or "",
            "foto_url": _foto_instrutor_url(claims),
        },
        "kpis": {
            "alunos_total": len(alunos),
            "alunos_ativos": tela.get("alunos_ativos", 0),
            "alunos_inativos": tela.get("alunos_inativos", 0),
            "treinos_total": tela.get("treino_count", 0),
            "avaliacoes_total": tela.get("avaliacao_count", 0),
            "avaliacoes_mes": tela.get("avaliacoes_mes", 0),
            "notificacoes_nao_lidas": notificacoes.get(
                "nao_lidas", 0),
        },
        "alunos_status": {
            "labels": ["Ativos", "Inativos", "Sem status"],
            "valores": [
                sum(1 for a in alunos
                    if a["status"].lower().startswith("ativ")),
                sum(1 for a in alunos
                    if a["status"].lower().startswith("inativ")),
                sum(1 for a in alunos
                    if not a["status"].lower().startswith(
                        ("ativ", "inativ"))),
            ],
        },
        "treinos_semana": {
            "labels": tela.get("treinos_semana_labels") or [],
            "valores": tela.get("treinos_semana_valores") or [],
            "fonte": tela.get("treinos_semana_fonte") or "",
        },
        "kpi_validade": _serializar(tela.get("kpi_validade") or {}),
        "pendencias_treino": _serializar(
            tela.get("pendencias_treino") or {}),
        "kpi_aulas": _serializar(tela.get("kpi_aulas") or {}),
        "kpi_conferencia": _serializar(
            tela.get("kpi_conferencia") or {}),
        "alunos": alunos,
        "agenda": [
            _aula_json(d)
            for d in tela.get("aulas_experimentais_detalhes") or []
        ],
        "agenda_disponivel": bool(tela.get("agenda_disponivel")),
        "notificacoes": _notificacoes_json(notificacoes),
        "erro": tela.get("error") or "",
    }


def _aluno_do_instrutor(claims, cod_aluno):
    """True somente se o aluno e deste instrutor (tenant atual)."""
    linha = base._linha("aluno", "cod_aluno", cod_aluno)
    if not linha:
        return False
    dono = linha.get("Cod_instrutor")
    if dono is None:
        dono = linha.get("cod_instrutor")
    try:
        return int(dono) == int(claims["cod_instrutor"])
    except (TypeError, ValueError):
        return False


def _exigir_aluno(claims, cod_aluno):
    if not _aluno_do_instrutor(claims, cod_aluno):
        # Aluno de outro instrutor/outra academia nao existe
        # para este pedido: 404 sem vazar cadastro alheio.
        raise ErroDominio("Aluno não encontrado.", status=404)


def _eu_instrutor_json(claims):
    """Meus dados/meu cadastro do instrutor, sem documento."""
    linha = base._linha(
        "instrutor", "cod_instrutor", claims["cod_instrutor"]) or {}
    return {
        "cod_instrutor": claims["cod_instrutor"],
        "nome": nome_completo(
            linha.get("nome"), linha.get("sobrenome"))
        or claims.get("nome") or "",
        "academia_nome": claims.get("academia_nome") or "",
        "email": limpar_none(linha.get("email")),
        "telefone": limpar_none(linha.get("telefone")),
        "status": status_texto(linha.get("status")),
        "funcao": limpar_none(linha.get("funcao")),
        "data_admissao": _serializar(linha.get("data_admissao")),
        "foto_url": _foto_instrutor_url(claims),
    }


@_com_instrutor
def eu(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    return _resposta({
        "papel": "instrutor",
        "instrutor": _eu_instrutor_json(claims),
        # Meu cadastro no formato do modal web + ciencia.
        "cadastro": _cadastro_json(
            claims, "instrutor", claims["cod_instrutor"]),
    })


@_com_instrutor
def eu_contato(request, claims):
    """Instrutor altera o proprio e-mail/telefone (Meus dados)."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")

    def revogar(papel, codigo, antes, novos):
        contas_servicos.revogar_convite_se_mudou(
            claims.get("academia_id"), claims.get("sub"), "",
            papel, codigo, antes, novos)

    resultado = academia_servicos.editar_proprio_instrutor(
        _contexto_instrutor(claims, request),
        claims["cod_instrutor"],
        {"email": dados.get("email"),
         "telefone": dados.get("telefone"),
         "nome": dados.get("nome"),
         "status": dados.get("status"),
         "funcao": dados.get("funcao"),
         "num_confef": dados.get("num_confef")},
        revogar)
    return _resposta({
        "ok": True,
        "mensagem": resultado.mensagem
        or "Seus dados foram atualizados.",
        "instrutor": _eu_instrutor_json(claims),
    })


@_com_instrutor
def inicio(request, claims):
    """Abertura do app do instrutor numa chamada so."""
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    tela = _dashboard(claims)
    notificacoes = servicos_notificacoes.listar(
        base.supabase, "instrutor", claims["cod_instrutor"], 0)
    return _resposta(_inicio_json(claims, tela, notificacoes))


@_com_instrutor
def aluno_detalhe(request, claims, cod_aluno):
    """Ficha do aluno dele: treinos e avaliacoes, sem financeiro."""
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    _exigir_aluno(claims, cod_aluno)
    tela = _dashboard(claims)
    bases = tela.get("avaliacao_base_por_aluno") or {}
    aluno = next(
        (a for a in tela.get("alunos") or []
         if str(a.get("cod_aluno")) == str(cod_aluno)), {})
    _erros, perfil = servicos_telas.dados_perfil(cod_aluno)
    return _resposta({
        "aluno": _aluno_json(aluno, bases.get(str(cod_aluno))),
        "treinos": [_treino_json(t)
                    for t in perfil.get("treinos") or []],
        "avaliacoes": _avaliacoes_json(perfil),
    })


@_com_instrutor
def aluno_contato(request, claims, cod_aluno):
    """Instrutor ajusta so e-mail/telefone do aluno dele."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    _exigir_aluno(claims, cod_aluno)
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    email = str(dados.get("email") or "").strip()
    telefone = str(dados.get("telefone") or "").strip()
    if email and "@" not in email:
        return _erro("Informe um e-mail válido.")
    digitos = "".join(c for c in telefone if c.isdigit())
    if telefone and not 10 <= len(digitos) <= 15:
        return _erro("Informe um telefone válido com DDD.")
    # editar_aluno com eh_admin=False trava documento/status/
    # plano/instrutor/nome mesmo via corpo forjado.
    resultado = academia_servicos.editar_aluno(
        _contexto_instrutor(claims, request), cod_aluno,
        {"nome": "", "email": email, "telefone": telefone,
         "cpf": dados.get("cpf") or "",
         "status": dados.get("status"),
         "plano": dados.get("plano")},
        eh_admin=False, eh_proprio_aluno=False,
        revogar_convite_se_mudou=lambda *a, **k: None)
    if resultado.dados.get("nivel") == "error":
        return _erro(resultado.mensagem, status=400)
    return _resposta({
        "ok": True,
        "mensagem": resultado.mensagem
        or "Contato do aluno atualizado.",
        "email": email, "telefone": telefone,
    })


@_com_instrutor
def criar_treino(request, claims, cod_aluno):
    """Montar treino do aluno dele, com exercicios do catalogo."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    _exigir_aluno(claims, cod_aluno)
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    exercicios = dados.get("exercicios") or []
    if not isinstance(exercicios, list) or not exercicios:
        return _erro("Adicione ao menos um exercício ao treino.")
    if len(exercicios) > 100:
        return _erro("Envie no máximo 100 exercícios por vez.")
    contexto = _contexto_instrutor(claims, request)
    resultado = treinos_servicos.adicionar_treino(
        contexto,
        {
            "cod_aluno": cod_aluno,
            "tipo_treino": dados.get("tipo_treino"),
            "dia_semana": dados.get("dia_semana"),
            "objetivo": dados.get("objetivo") or "",
            "observacoes": dados.get("observacoes") or "",
            "data_inicio": dados.get("data_inicio"),
            "data_final": dados.get("data_final"),
        },
        claims["cod_instrutor"],
        lambda codigo: _aluno_do_instrutor(claims, codigo))
    cod_treino = resultado.dados.get("cod_treino")
    if not cod_treino:
        # Sem o codigo gerado nao ha onde pendurar os
        # exercicios: erro honesto, nada pela metade no app.
        raise ErroDominio(
            "O treino foi criado, mas o servidor não devolveu "
            "o código dele. Confira no sistema web antes de "
            "montar outro.", status=500)
    itens = []
    for ex in exercicios:
        if not isinstance(ex, dict):
            return _erro("Exercício inválido na lista.")
        itens.append({
            "cod_treino": cod_treino,
            "exercicio": ex.get("nome_exercicio")
            or ex.get("exercicio") or ex.get("nome"),
            "serie": ex.get("serie"),
            "repeticao": ex.get("repeticoes")
            or ex.get("repeticao"),
            "intervalo": ex.get("intervalo") or "60s",
            "carga": ex.get("carga"),
        })
    treinos_servicos.adicionar_exercicios(
        contexto, {"exercicios": itens},
        lambda codigo: str(codigo) == str(cod_treino))
    return _resposta({
        "ok": True,
        "cod_treino": cod_treino,
        "mensagem": "Treino montado e enviado ao aluno.",
    })


@_com_instrutor
def salvar_avaliacao(request, claims, cod_aluno):
    """Avaliacao do aluno dele; altura fixa da primeira.

    O servico do web trava a altura no servidor e recalcula
    o IMC; meta/observacoes vem pre-preenchidas da primeira
    no app, mas vale o que o instrutor salvar.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    _exigir_aluno(claims, cod_aluno)
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    resultado = treinos_servicos.salvar_avaliacao(
        _contexto_instrutor(claims, request),
        claims["cod_instrutor"],
        {
            "cod_aluno": cod_aluno,
            "data_avaliacao": dados.get("data_avaliacao"),
            "peso": dados.get("peso"),
            "altura": dados.get("altura"),
            "meta": dados.get("meta"),
            "observacoes": dados.get("observacoes") or "",
            "validade_ate": dados.get("validade_ate"),
        },
        lambda codigo: _aluno_do_instrutor(claims, codigo))
    return _resposta({
        "ok": True,
        "mensagem": resultado.mensagem
        or "Avaliação salva com sucesso!",
    })


@_com_instrutor
def catalogo(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    return _resposta({
        "exercicios": treinos_servicos.catalogo_exercicios(),
    })


@_com_instrutor
def agenda_presenca(request, claims, aula_id):
    """Presenca/falta/cancelamento da aula experimental dele."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    resultado = academia_servicos.registrar_presenca_aula(
        _contexto_instrutor(claims, request), aula_id,
        str(dados.get("resultado") or ""))
    return _resposta({
        "ok": True,
        "status": resultado.dados.get("status") or "",
        "mensagem": resultado.mensagem,
    })


@_com_instrutor
def notificacoes(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    try:
        desde = int(request.GET.get("desde") or 0)
    except (TypeError, ValueError):
        desde = 0
    desde = min(max(desde, 0), 10 ** 18)
    dados = servicos_notificacoes.listar(
        base.supabase, "instrutor", claims["cod_instrutor"], desde)
    return _resposta(_notificacoes_json(dados, desde))


@_com_instrutor
def notificacoes_lidas(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    return _resposta(servicos_notificacoes.marcar_lidas(
        base.supabase, "instrutor", claims["cod_instrutor"], dados))


@_com_instrutor
def push_aparelho(request, claims):
    return _push_aparelho(request, claims, "instrutor")


@_com_instrutor
def eu_foto(request, claims):
    """Foto do proprio instrutor: ver (GET) e trocar (POST)."""
    academia_id = claims.get("academia_id")
    tipo = imagens.TIPO_POR_PAPEL["instrutor"]
    if request.method == "GET":
        achado = imagens.bytes_imagem(
            academia_id, tipo, claims["cod_instrutor"])
        if not achado:
            return _erro("Sem foto de perfil.", status=404)
        dados_bytes, mime, hash_sha256 = achado
        resposta = HttpResponse(dados_bytes, content_type=mime)
        resposta["ETag"] = f'"{hash_sha256}"'
        resposta["Cache-Control"] = "private, max-age=3600"
        resposta["X-Content-Type-Options"] = "nosniff"
        return resposta
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        processada = imagens.processar_foto(request.FILES.get("foto"))
        registro = imagens.salvar(
            academia_id, tipo, claims["cod_instrutor"], processada)
    except imagens.ErroImagem as erro:
        return _erro(str(erro), status=400)
    versao = (registro.hash_sha256 or "")[:12]
    return _resposta({
        "ok": True, "mensagem": "Foto de perfil atualizada.",
        "foto_url": f"/api/app/v1/instrutor/eu/foto/?v={versao}",
    })


@_com_instrutor
def eu_foto_remover(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        removida = imagens.remover(
            claims.get("academia_id"),
            imagens.TIPO_POR_PAPEL["instrutor"],
            claims["cod_instrutor"])
    except imagens.ErroImagem as erro:
        return _erro(str(erro), status=400)
    return _resposta({
        "ok": True, "removida": bool(removida),
        "mensagem": ("Foto de perfil removida." if removida
                     else "Você não tinha foto de perfil."),
        "foto_url": "",
    })


@_com_instrutor
def eu_cadastro(request, claims):
    """Salvar Meu cadastro (formato do modal web, com ciencia)."""
    return _salvar_cadastro(
        request, claims, "instrutor", claims["cod_instrutor"],
        _contexto_instrutor(claims, request))


def _fila_conferencia_json(claims):
    """Pendencias dos alunos dele, como a tela web /conferencia/.

    So nome, estado e campos pendentes: sem documento e sem
    financeiro, e aluno de outro instrutor nao entra.
    """
    academia = None
    academia_id = claims.get("academia_id")
    if academia_id:
        from ...models_plataforma import Academia
        from ..contas import convites
        try:
            academia = (Academia.objects.using(convites.alias())
                        .filter(pk=academia_id).first())
        except Exception:
            academia = None
    if academia is None:
        return [], False
    fila = []
    for item in onboarding.fila(
            academia, cod_instrutor=claims["cod_instrutor"]):
        conferencia = item["conferencia"]
        fila.append({
            "cod_aluno": conferencia.cod_registro,
            "nome": item["nome"],
            "estado": conferencia.estado,
            "estado_label": conferencia.get_estado_display(),
            "campos_pendentes": list(
                conferencia.campos_pendentes or []),
            "divergencia": conferencia.divergencia or "",
        })
    return fila, onboarding.disponivel()


@_com_instrutor
def conferencia(request, claims):
    """Conferencia: pendencias dos alunos + cards do titular."""
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    fila, disponivel = _fila_conferencia_json(claims)
    dados = _conferencia_json(
        claims, "instrutor", claims["cod_instrutor"])
    dados["fila"] = fila
    dados["fila_disponivel"] = disponivel
    return _resposta(dados)


@_com_instrutor
def conferencia_acao(request, claims):
    """Dar OK, sinalizar divergencia ou avisar o aluno dele."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    academia_id = claims.get("academia_id")
    academia = None
    if academia_id:
        from ...models_plataforma import Academia
        from ..contas import convites
        academia = (Academia.objects.using(convites.alias())
                    .filter(pk=academia_id).first())
    if academia is None:
        return _erro(
            "Fila de conferência é da academia vinculada.",
            status=403)
    from .views import _ator_usuario
    resultado = servicos_importacao.acao_conferencia(
        _contexto_instrutor(claims, request), academia,
        claims["cod_instrutor"],
        {"acao": str(dados.get("acao") or ""),
         "cod_aluno": dados.get("cod_aluno"),
         "divergencia": str(dados.get("divergencia") or "")},
        _ator_usuario(claims))
    fila, disponivel = _fila_conferencia_json(claims)
    return _resposta({
        "ok": True,
        "mensagem": resultado.mensagem or "Conferência atualizada.",
        "fila": fila,
        "fila_disponivel": disponivel,
    })


@_com_instrutor
def conferencia_exclusao(request, claims):
    return _solicitar_exclusao(
        request, claims, "instrutor", claims["cod_instrutor"],
        _contexto_instrutor(claims, request))


@_com_instrutor
def conferencia_exportar(request, claims):
    return _exportar_dados(
        request, claims, "instrutor", claims["cod_instrutor"])
