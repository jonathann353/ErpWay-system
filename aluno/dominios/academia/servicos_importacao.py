"""Servicos das telas de importacao e onboarding, sem request.

Admin importa so para a academia dele e valida a fila da
propria academia; instrutor da OK/sinaliza so aluno dele;
aluno/instrutor completam so o proprio cadastro. Trial
vencido somente leitura trava no contexto tambem.
"""

import secrets

from django.core.cache import cache
from django.db import DatabaseError

from ..core.servicos import ErroDominio, Resultado
from ..academia import importacao, onboarding
from ...models_plataforma import LoteImportacao

def contexto_importacao(academia):
    contexto = {
        "academia": academia,
        "disponivel": importacao.tabelas_disponiveis(),
        "previa": None,
        "token_previa": "",
        "lotes": [],
        "fila": [],
    }
    if academia is None:
        contexto["aviso"] = (
            "Importacao e da academia vinculada: sessao legada "
            "sem academia nao importa. Entre pelo convite da "
            "academia para implantar os dados dela.")
        return contexto
    if not contexto["disponivel"]:
        contexto["aviso"] = (
            "Importacao aguardando a migration 0008 ser aplicada "
            "no passo de migrations (backup, plano e "
            "autorizacao). Nada e gravado ate la.")
        return contexto
    contexto["lotes"] = list(
        LoteImportacao.objects.using(importacao.alias()).filter(
            academia=academia)[:10])
    contexto["fila"] = onboarding.fila(academia)
    return contexto


def acao_importacao(contexto, academia, acao, dados_post, arquivo,
                    ator):
    """Executa a acao do POST; Resultado com redirect ou previa."""
    contexto.exigir_escrita()
    try:
        if acao == "previa":
            if arquivo is None:
                raise importacao.ErroImportacao(
                    "Escolha a planilha para a previa.")
            linhas, arquivo_hash = importacao.ler_arquivo(arquivo)
            previa = importacao.validar(academia, linhas)
            token = secrets.token_urlsafe(24)
            cache.set(f"importacao_previa:{token}", {
                "academia_id": academia.pk,
                "ator_id": contexto.usuario_id,
                "arquivo_hash": arquivo_hash,
                "nome_arquivo": arquivo.name,
                "linhas": linhas,
            }, timeout=900)
            return Resultado(dados={"previa": previa,
                                    "token_previa": token})
        if acao == "confirmar":
            token = dados_post.get("token_previa") or ""
            guardado = cache.get(f"importacao_previa:{token}")
            if not guardado or guardado["academia_id"] != \
                    academia.pk or guardado["ator_id"] != \
                    contexto.usuario_id:
                raise importacao.ErroImportacao(
                    "Previa expirada. Envie a planilha de novo "
                    "para conferir antes de gravar.")
            lote = importacao.importar(
                academia, guardado["linhas"],
                guardado["arquivo_hash"],
                guardado["nome_arquivo"], ator,
                contexto.username or "")
            cache.delete(f"importacao_previa:{token}")
            conferencia = lote.conferencia
            return Resultado(
                mensagem=(
                    f"Importacao concluida (lote {lote.pk}): "
                    f"{conferencia['alunos_ativos']} alunos "
                    f"ativos, mensalidades somando R$ "
                    f"{conferencia['soma_mensalidades']}, "
                    f"{conferencia['vencimentos_7_dias']} "
                    "vencimento(s) em 7 dias, dividas abertas "
                    f"R$ {conferencia['dividas_abertas']}. "
                    "Acesso dos importados nasce por convite, "
                    "sem senha migrada."),
                dados={"redirect": "importacao"})
        if acao == "desfazer":
            lote = LoteImportacao.objects.using(
                importacao.alias()).filter(
                    pk=dados_post.get("lote_id"),
                    academia=academia).first()
            if lote is None:
                raise importacao.ErroImportacao(
                    "Lote fora da sua academia.")
            importacao.desfazer_lote(
                academia, lote, ator, contexto.username or "")
            return Resultado(mensagem=f"Lote {lote.pk} desfeito.",
                             dados={"redirect": "importacao"})
        if acao == "validar":
            onboarding.validar_admin(
                academia, dados_post.get("conferencia_id"), ator)
            return Resultado(mensagem="Cadastro validado.",
                             dados={"redirect": "importacao"})
        if acao == "validar_lote":
            validados, recusados = onboarding.validar_lote_admin(
                academia, ator)
            return Resultado(
                mensagem=f"{validados} cadastro(s) validado(s) em lote.",
                dados={"redirect": "importacao",
                       "avisos": list(recusados)})
        if acao in ("resolver", "devolver"):
            onboarding.resolver_ou_devolver(
                academia, dados_post.get("conferencia_id"), acao, ator)
            return Resultado(mensagem="Divergencia tratada na fila.",
                             dados={"redirect": "importacao"})
    except (importacao.ErroImportacao,
            onboarding.ErroOnboarding) as erro:
        raise ErroDominio(str(erro))
    except DatabaseError:
        raise ErroDominio(
            "Nao foi possivel concluir agora. Nada foi "
            "gravado pela metade: a importacao e transacional.")
    return Resultado()


def contexto_conferencia(academia, cod_instrutor):
    contexto = {"academia": academia, "fila": [],
                "disponivel": onboarding.disponivel()}
    if academia is None or not cod_instrutor:
        contexto["aviso"] = (
            "Fila de conferencia e da academia vinculada.")
        return contexto
    contexto["fila"] = onboarding.fila(
        academia, cod_instrutor=cod_instrutor)
    return contexto


def acao_conferencia(contexto, academia, cod_instrutor, dados_post,
                     ator):
    contexto.exigir_escrita()
    try:
        cod_aluno = int(dados_post.get("cod_aluno") or 0)
        if dados_post.get("acao") == "ok":
            onboarding.ok_instrutor(
                academia, cod_aluno, cod_instrutor, ator)
            return Resultado(
                mensagem="OK registrado; o admin valida e "
                         "fecha o cadastro.")
        if dados_post.get("acao") == "sinalizar":
            onboarding.sinalizar(
                academia, cod_aluno, cod_instrutor,
                dados_post.get("divergencia", ""), ator)
            return Resultado(
                mensagem="Divergencia sinalizada para o "
                         "admin e o aluno corrigirem.")
        return Resultado()
    except (ValueError, onboarding.ErroOnboarding) as erro:
        raise ErroDominio(str(erro))


def completar_cadastro(contexto, academia, papel, codigo, dados_post,
                       ator):
    """Resultado com mensagem/nivel, ou ErroDominio do onboarding."""
    contexto.exigir_escrita()
    try:
        if dados_post.get("acao") == "pular":
            onboarding.adiar_lembrete(academia, papel, codigo, ator)
            return Resultado(
                mensagem="Tudo bem: voce usa o sistema normal e "
                         "completa depois pelo lembrete.",
                dados={"nivel": "info"})
        conferencia = onboarding.completar(
            academia, papel, codigo, dados_post, ator)
        if conferencia.estado == "completado":
            return Resultado(mensagem=(
                "Cadastro completado. O instrutor confere e "
                "o admin valida; dado sensivel novo so vale "
                "depois da validacao."))
        return Resultado(
            mensagem="Dados salvos. Ainda faltam: "
                     + ", ".join(conferencia.campos_pendentes)
                     + ". Voce pode completar depois.",
            dados={"nivel": "info"})
    except onboarding.ErroOnboarding as erro:
        raise ErroDominio(str(erro))
