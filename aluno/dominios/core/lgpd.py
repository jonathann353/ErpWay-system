"""LGPD operacional (Fase 6): consentimento e direitos.

Texto claro e mecanismo no sistema, sem prometer conformidade
juridica absoluta: os textos de privacidade/termos precisam de
revisao juridica antes da venda (docs/fase6/).

Regras que este modulo garante no codigo:

- consentimento/ciencia registrado com versao, origem, ator e
  data no aceite de convite e no onboarding; sem a tabela da
  migration 0009, o aceite avisa honestamente em vez de fingir
  que registrou;
- aluno/instrutor exporta somente os proprios dados, da propria
  academia; admin exporta somente a academia dele; o dono da
  plataforma nao exporta dado de aluno (sem impersonacao);
- exclusao e solicitacao decidida pelo admin da academia:
  aprovada, anonimiza identificadores e preserva historico
  financeiro e auditoria retidos; nada e apagado no pedido.
"""

import csv
import io
import json
from datetime import date, datetime
from decimal import Decimal

from django.conf import settings
from django.db import DatabaseError, connections, models, transaction
from django.db.models.functions import Cast
from django.utils import timezone

from ...models_espelho import (
    AlunoEspelho,
    AvaliacaoFisicaEspelho,
    ExercicioEspelho,
    InstrutorEspelho,
    NotificacaoEspelho,
    PagamentoEspelho,
    PlanoEspelho,
    TreinoEspelho,
)
from . import imagens, leituras_orm
from ...models_plataforma import (
    AuditoriaPlataforma,
    ConferenciaCadastro,
    ConsentimentoTitular,
    ConvitePrimeiroAcesso,
    SolicitacaoTitular,
)

TABELAS_LGPD = (
    "plataforma_consentimento_titular",
    "plataforma_solicitacao_titular",
)

CAMPO_CIENCIA = "ciencia_privacidade"
MENSAGEM_CIENCIA = (
    "Para continuar, confirme que leu a Politica de Privacidade "
    "e os Termos de Uso.")
MENSAGEM_AGUARDA_0009 = (
    "O registro de consentimento aguarda a migration 0009 ser "
    "aplicada no passo de migrations. Tente de novo depois ou "
    "fale com a administracao.")


class ErroLgpd(ValueError):
    pass


def alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def tabelas_disponiveis():
    """True somente com as tabelas da migration 0009 aplicadas."""
    try:
        conexao = connections[alias()]
        with conexao.cursor() as cursor:
            tabelas = set(
                conexao.introspection.table_names(cursor))
    except DatabaseError:
        return False
    return all(t in tabelas for t in TABELAS_LGPD)


def versao_textos():
    return getattr(settings, "ERP_PRIVACIDADE_VERSAO",
                   "2026-12-23.1")


def contato_privacidade():
    return getattr(settings, "ERP_PRIVACIDADE_CONTATO_EMAIL", "")


def controlador_nome():
    return getattr(settings, "ERP_CONTROLADOR_NOME", "ERP Way")


def ciencia_marcada(dados_post):
    valor = (dados_post or {}).get(CAMPO_CIENCIA)
    return str(valor or "").strip().lower() in (
        "on", "1", "true", "sim", "yes")


def ciencia_vigente(usuario_id=None, academia_id=None, papel="",
                    cod_registro=None, usando=None):
    """Ciencia ja dada para a versao atual, ou None.

    Ciencia nao se pede duas vezes: registrada para esta versao,
    o campo volta marcado e desabilitado e salvar de novo nao
    duplica. Versao nova dos textos nao encontra registro e a
    ciencia e pedida outra vez.
    """
    if not usuario_id or not tabelas_disponiveis():
        return None
    consulta = ConsentimentoTitular.objects.using(
        usando or alias()).filter(
            usuario_id=usuario_id, academia_id=academia_id,
            papel=papel or "", cod_registro=cod_registro,
            tipo="privacidade_termos", versao=versao_textos(),
            aceito=True)
    return consulta.order_by("-criado_em", "-id").first()


def registrar_consentimento(usuario, origem, academia_id=None,
                            papel="", cod_registro=None,
                            aceito=True, usando=None):
    """Grava a ciencia na transacao de quem chama, sem duplicar."""
    existente = ciencia_vigente(
        usuario_id=getattr(usuario, "pk", None),
        academia_id=academia_id, papel=papel,
        cod_registro=cod_registro, usando=usando)
    if existente is not None and aceito:
        return existente
    return ConsentimentoTitular.objects.using(
        usando or alias()).create(
            academia_id=academia_id,
            usuario=usuario,
            ator_rotulo=getattr(usuario, "username", "") or "",
            papel=papel or "",
            cod_registro=cod_registro,
            versao=versao_textos(),
            aceito=aceito,
            origem=origem)


def _serializar(valor):
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return str(valor)
    return valor


def _linha(modelo_obj, campos):
    return {
        campo: _serializar(getattr(modelo_obj, campo, None))
        for campo in campos
    }


def _linhas(consulta, campos):
    """Linhas como dict serializavel.

    Decimal do espelho (numeric sem escala no PostgreSQL) e
    lido como texto via Cast: o conversor do SQLite de teste
    nao quantiza a precisao espelhada, e o valor exportado
    continua exato.
    """
    modelo = consulta.model
    anotacoes = {}
    nomes = []
    for campo in campos:
        try:
            definicao = modelo._meta.get_field(campo)
        except Exception:
            definicao = None
        if isinstance(definicao, models.DecimalField):
            anotacoes[f"_txt_{campo}"] = Cast(
                campo, models.CharField())
            nomes.append(f"_txt_{campo}")
        else:
            nomes.append(campo)
    linhas = []
    for linha in consulta.annotate(**anotacoes).values(*nomes):
        limpa = {}
        for campo in campos:
            valor = linha.get(f"_txt_{campo}", linha.get(campo))
            limpa[campo] = _serializar(valor)
        linhas.append(limpa)
    return linhas


def _registro_titular(papel, codigo, academia_id):
    """Registro do titular somente dentro da academia dele."""
    modelo, pk = ((AlunoEspelho, "cod_aluno") if papel == "aluno"
                  else (InstrutorEspelho, "cod_instrutor"))
    consulta = modelo.objects.using(alias()).filter(
        **{pk: codigo})
    if papel == "instrutor" and not \
            leituras_orm.coluna_sobrenome_instrutor_existe():
        consulta = consulta.defer("sobrenome")
    registro = consulta.first()
    if papel == "instrutor":
        leituras_orm.marcar_sobrenome_instrutor_ausente(registro)
    if registro is None:
        return None
    if academia_id is not None and \
            registro.academia_id != academia_id:
        return None
    if academia_id is None and registro.academia_id is not None:
        return None
    return registro


def exportar_titular(papel, codigo, academia_id):
    """Dados do proprio titular, somente do tenant dele."""
    registro = _registro_titular(papel, codigo, academia_id)
    if registro is None:
        raise ErroLgpd(
            "Cadastro nao encontrado na sua academia.")
    uso = alias()
    dados = {
        "exportado_em": timezone.now().isoformat(),
        "versao_privacidade": versao_textos(),
        "papel": papel,
        "academia_id": academia_id,
    }
    if papel == "aluno":
        dados["cadastro"] = _linha(registro, (
            "cod_aluno", "nome", "sobrenome", "documento",
            "email", "telefone", "data_nascimento", "sexo",
            "status", "observacoes", "cod_instrutor_id",
            "cod_plano_id"))
        planos = _linhas(
            PlanoEspelho.objects.using(uso).filter(
                pk=registro.cod_plano_id),
            ("id", "nome", "valor_mensal", "duracao_meses")) \
            if registro.cod_plano_id else []
        dados["plano"] = planos[0] if planos else None
        dados["pagamentos"] = _linhas(
            PagamentoEspelho.objects.using(uso).filter(
                aluno_id=codigo).order_by("id"),
            ("id", "valor", "status", "criado_em",
             "data_pagamento"))
        treinos = list(TreinoEspelho.objects.using(uso).filter(
            cod_aluno_id=codigo).order_by("cod_treino"))
        dados["treinos"] = [
            _linha(t, ("cod_treino", "tipo_treino", "objetivo",
                       "data_inicio", "data_final", "conclusao",
                       "dia_semana", "criado_em"))
            for t in treinos]
        dados["exercicios"] = [
            _linha(e, ("cod_exercicio", "cod_treino_id",
                       "exercicio", "serie", "repeticao",
                       "intervalo", "carga", "concluido"))
            for e in ExercicioEspelho.objects.using(uso).filter(
                cod_treino_id__in=[
                    t.cod_treino for t in treinos
                ]).order_by("cod_exercicio")]
        dados["avaliacoes"] = _linhas(
            AvaliacaoFisicaEspelho.objects.using(uso).filter(
                cod_aluno_id=codigo).order_by("id"),
            ("id", "data_avaliacao", "peso", "altura", "imc",
             "meta", "observacoes"))
    else:
        campos_i = ["cod_instrutor", "nome"]
        if leituras_orm.coluna_sobrenome_instrutor_existe():
            campos_i.append("sobrenome")
        campos_i += ["num_confef", "telefone", "funcao",
                     "data_admissao", "status", "email"]
        dados["cadastro"] = _linha(registro, tuple(campos_i))
        dados["alunos_vinculados"] = [
            _linha(a, ("cod_aluno", "nome", "sobrenome",
                       "status"))
            for a in AlunoEspelho.objects.using(uso).filter(
                cod_instrutor_id=codigo,
                academia_id=academia_id).order_by("cod_aluno")]
        dados["avaliacoes_realizadas"] = [
            _linha(a, ("id", "cod_aluno_id", "data_avaliacao"))
            for a in AvaliacaoFisicaEspelho.objects.using(
                uso).filter(
                    cod_instrutor_id=codigo).order_by("id")]
    # Foto: metadados apenas, nunca os bytes no export.
    foto = imagens.metadado(
        academia_id, imagens.TIPO_POR_PAPEL[papel], codigo)
    dados["foto_perfil"] = foto or {"presente": False}
    dados["notificacoes"] = [
        _linha(n, ("id", "tipo", "titulo", "mensagem", "lida",
                   "criado_em"))
        for n in NotificacaoEspelho.objects.using(uso).filter(
            destinatario_papel=papel,
            destinatario_codigo=codigo,
            academia_id=academia_id).order_by("id")]
    if tabelas_disponiveis():
        dados["consentimentos"] = [
            _linha(c, ("tipo", "versao", "aceito", "origem",
                       "criado_em"))
            for c in ConsentimentoTitular.objects.using(uso).filter(
                papel=papel, cod_registro=codigo,
                academia_id=academia_id).order_by("id")]
        dados["solicitacoes"] = [
            _linha(s, ("tipo", "status", "criado_em",
                       "decidido_em", "concluido_em"))
            for s in SolicitacaoTitular.objects.using(uso).filter(
                papel=papel, cod_registro=codigo,
                academia_id=academia_id).order_by("id")]
    return dados


def _instrutores_academia(uso, academia_id):
    consulta = InstrutorEspelho.objects.using(uso).filter(
        academia_id=academia_id).order_by("cod_instrutor")
    if not leituras_orm.coluna_sobrenome_instrutor_existe():
        consulta = consulta.defer("sobrenome")
        return [leituras_orm.marcar_sobrenome_instrutor_ausente(i)
                for i in consulta]
    return consulta


def exportar_academia(academia):
    """Dados da academia do admin, somente dela."""
    uso = alias()
    return {
        "exportado_em": timezone.now().isoformat(),
        "versao_privacidade": versao_textos(),
        "academia": {
            "id": academia.pk, "nome": academia.nome,
            "slug": academia.slug, "status": academia.status,
            "plano_saas": academia.plano_saas,
        },
        "instrutores": [
            _linha(i, tuple(
                ["cod_instrutor", "nome"] +
                (["sobrenome"] if
                 leituras_orm.coluna_sobrenome_instrutor_existe()
                 else []) +
                ["num_confef", "telefone", "funcao", "status",
                 "email"]))
            for i in _instrutores_academia(uso, academia.pk)],
        "planos": _linhas(
            PlanoEspelho.objects.using(uso).filter(
                academia_id=academia.pk).order_by("id"),
            ("id", "nome", "valor_mensal", "duracao_meses")),
        "alunos": [
            _linha(a, ("cod_aluno", "nome", "sobrenome",
                       "documento", "email", "telefone",
                       "status", "cod_instrutor_id",
                       "cod_plano_id"))
            for a in AlunoEspelho.objects.using(uso).filter(
                academia_id=academia.pk).order_by("cod_aluno")],
        "pagamentos": _linhas(
            PagamentoEspelho.objects.using(uso).filter(
                academia_id=academia.pk).order_by("id"),
            ("id", "aluno_id", "valor", "status", "criado_em",
             "data_pagamento")),
        # Logo e fotos: metadados apenas, nunca os bytes.
        "imagens": imagens.metadados_da_academia(academia.pk),
    }


def para_json(dados):
    return json.dumps(dados, ensure_ascii=False, indent=2,
                      default=str)


def para_csv(dados):
    """CSV achatado: secao;campo;valor, uma linha por campo."""
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";")
    escritor.writerow(["secao", "campo", "valor"])

    def despejar(secao, valor):
        if isinstance(valor, dict):
            for campo, item in valor.items():
                despejar(f"{secao}.{campo}" if secao else campo,
                         item)
        elif isinstance(valor, list):
            for indice, item in enumerate(valor):
                despejar(f"{secao}[{indice}]", item)
        else:
            escritor.writerow([secao, "", "" if valor is None
                               else valor])

    despejar("", dados)
    return saida.getvalue()


def solicitar_exclusao(academia, papel, codigo, usuario,
                       motivo=""):
    """Registra o pedido; nada e apagado neste passo."""
    if not tabelas_disponiveis():
        raise ErroLgpd(MENSAGEM_AGUARDA_0009)
    if _registro_titular(papel, codigo, academia.pk) is None:
        raise ErroLgpd("Cadastro nao encontrado na sua academia.")
    uso = alias()
    existente = SolicitacaoTitular.objects.using(uso).filter(
        academia=academia, papel=papel, cod_registro=codigo,
        tipo=SolicitacaoTitular.Tipo.EXCLUSAO,
        status=SolicitacaoTitular.Status.PENDENTE).first()
    if existente is not None:
        return existente, False
    solicitacao = SolicitacaoTitular.objects.using(uso).create(
        academia=academia, solicitante=usuario, papel=papel,
        cod_registro=codigo, motivo=(motivo or "")[:2000])
    AuditoriaPlataforma.objects.using(uso).create(
        academia=academia, ator=usuario,
        ator_rotulo=getattr(usuario, "username", "") or "",
        acao="lgpd_exclusao_solicitada", entidade=papel,
        entidade_id=str(codigo),
        detalhes={"solicitacao_id": solicitacao.pk})
    return solicitacao, True


def _email_anonimo(papel, codigo):
    return f"anonimizado-{papel}-{codigo}@removido.erpway.local"


def _anonimizar(solicitacao):
    """Anonimiza identificadores; financeiro/auditoria ficam."""
    uso = alias()
    papel, codigo = solicitacao.papel, solicitacao.cod_registro
    academia_id = solicitacao.academia_id
    registro = _registro_titular(papel, codigo, academia_id)
    if registro is None:
        raise ErroLgpd(
            "Cadastro nao encontrado na academia da solicitacao.")
    email_anonimo = _email_anonimo(papel, codigo)
    usuario_id = (registro.id_auth if papel == "aluno"
                  else registro.id_auth_id)
    if papel == "aluno":
        AlunoEspelho.objects.using(uso).filter(
            cod_aluno=codigo, academia_id=academia_id).update(
                nome="Titular anonimizado", sobrenome="",
                documento=None, email=email_anonimo,
                telefone=None, foto=None, data_nascimento=None,
                sexo=None, observacoes="", status="false",
                id_auth=None)
        PagamentoEspelho.objects.using(uso).filter(
            aluno_id=codigo, academia_id=academia_id).update(
                email=email_anonimo, qr_code=None,
                qr_code_base64=None)
        AvaliacaoFisicaEspelho.objects.using(uso).filter(
            cod_aluno_id=codigo,
            academia_id=academia_id).update(observacoes="")
        TreinoEspelho.objects.using(uso).filter(
            cod_aluno_id=codigo,
            academia_id=academia_id).update(
                objetivo="", observacoes="")
    else:
        campos_anon = {}
        if leituras_orm.coluna_sobrenome_instrutor_existe():
            campos_anon["sobrenome"] = ""
        InstrutorEspelho.objects.using(uso).filter(
            cod_instrutor=codigo,
            academia_id=academia_id).update(
                nome="Titular anonimizado", **campos_anon,
                num_confef="",
                telefone="", email=email_anonimo, status=False,
                id_auth=None)
    imagens.remover_sem_aviso(
        academia_id, imagens.TIPO_POR_PAPEL[papel], codigo)
    NotificacaoEspelho.objects.using(uso).filter(
        academia_id=academia_id, entidade=papel,
        entidade_codigo=codigo).update(ator_nome="")
    ConferenciaCadastro.objects.using(uso).filter(
        academia_id=academia_id, papel=papel,
        cod_registro=codigo).update(
            documento_pendente="", telefone_pendente="",
            email_pendente="", divergencia="")
    ConvitePrimeiroAcesso.objects.using(uso).filter(
        academia_id=academia_id, papel=papel,
        cod_registro=codigo).update(
            nome="", email=email_anonimo,
            status=ConvitePrimeiroAcesso.Status.REVOGADO)
    if usuario_id:
        from django.contrib.auth import get_user_model
        get_user_model().objects.using(uso).filter(
            pk=usuario_id).update(
                username=f"removido-{usuario_id}",
                email=email_anonimo, first_name="",
                last_name="", is_active=False)


def decidir_solicitacao(academia, solicitacao_id, aprovar, ator,
                        motivo=""):
    """Admin decide; aprovada anonimiza na mesma transacao."""
    if not tabelas_disponiveis():
        raise ErroLgpd(MENSAGEM_AGUARDA_0009)
    uso = alias()
    with transaction.atomic(using=uso):
        solicitacao = (SolicitacaoTitular.objects.using(uso)
                       .select_for_update()
                       .filter(pk=solicitacao_id,
                               academia=academia).first())
        if solicitacao is None:
            raise ErroLgpd(
                "Solicitacao fora da sua academia.")
        if solicitacao.status != \
                SolicitacaoTitular.Status.PENDENTE:
            raise ErroLgpd(
                "Solicitacao ja decidida; nada foi alterado.")
        solicitacao.decisao_motivo = (motivo or "")[:2000]
        solicitacao.decidido_por = ator
        solicitacao.decidido_em = timezone.now()
        if aprovar:
            _anonimizar(solicitacao)
            solicitacao.status = \
                SolicitacaoTitular.Status.CONCLUIDA
            solicitacao.concluido_em = timezone.now()
            acao = "lgpd_exclusao_concluida"
        else:
            solicitacao.status = \
                SolicitacaoTitular.Status.RECUSADA
            acao = "lgpd_exclusao_recusada"
        solicitacao.save(using=uso)
        AuditoriaPlataforma.objects.using(uso).create(
            academia=academia, ator=ator,
            ator_rotulo=getattr(ator, "username", "") or "",
            acao=acao, entidade=solicitacao.papel,
            entidade_id=str(solicitacao.cod_registro),
            detalhes={"solicitacao_id": solicitacao.pk})
    return solicitacao
