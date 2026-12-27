"""LGPD operacional: consentimento e direitos do titular.

Texto claro e mecanismo no sistema, sem prometer conformidade
juridica absoluta: os textos de privacidade/termos, prazos e
retencoes precisam de revisao juridica antes da venda.

Regras garantidas no codigo (H07):

- ciencia registrada com versao, origem, ator e data; a ultima
  decisao da versao atual governa, revogacao nao apaga a prova
  anterior e versao nova pede ciencia outra vez;
- aluno/instrutor exporta somente os proprios dados, com
  ``academia_id`` em todos os filhos; admin exporta somente a
  academia dele; dono da plataforma nao exporta dado de aluno;
- exclusao e solicitacao com prazo operacional derivado da
  data do pedido, decidida pelo admin da academia; aprovada,
  anonimiza identificadores em dominio, notificacoes, aula
  experimental, convites, conferencia, consentimento,
  solicitacoes, auditoria, importacao, conta, sessoes e foto,
  preservando financeiro/auditoria sem o nome e a logo da
  academia; rowcounts esperados sao conferidos e qualquer
  residuo desfaz a transacao inteira.
"""

import csv
import hashlib
import io
import json
import re
import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, models, transaction
from django.db.models import Q
from django.db.models.functions import Cast
from django.utils import timezone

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
from . import dispositivos, imagens, leituras_orm, schema
from ...models_plataforma import (
    AuditoriaPlataforma,
    ConferenciaCadastro,
    ConsentimentoTitular,
    ConviteAcademia,
    ConvitePrimeiroAcesso,
    DispositivoConfiavel,
    ItemImportacao,
    LoteImportacao,
    SolicitacaoTitular,
    VinculoAcademia,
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
ROTULO_ANONIMO = "Titular anonimizado"


class ErroLgpd(ValueError):
    pass


def alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def tabelas_disponiveis():
    """True somente com as tabelas da migration 0009 confirmadas."""
    return schema.tabelas_disponiveis(alias(), TABELAS_LGPD)


def versao_textos():
    return getattr(settings, "ERP_PRIVACIDADE_VERSAO",
                   "2026-12-23.1")


def contato_privacidade():
    return getattr(settings, "ERP_PRIVACIDADE_CONTATO_EMAIL", "")


def controlador_nome():
    return getattr(settings, "ERP_CONTROLADOR_NOME", "ERP Way")


def prazo_solicitacao_dias():
    try:
        dias = int(getattr(
            settings, "ERP_LGPD_PRAZO_SOLICITACAO_DIAS", 15))
    except (TypeError, ValueError):
        dias = 15
    return max(1, dias)


def prazo_solicitacao(solicitacao):
    """Prazo operacional derivado; sem campo novo nem migration."""
    criado = getattr(solicitacao, "criado_em", None)
    if criado is None:
        return None
    return criado + timedelta(days=prazo_solicitacao_dias())


def solicitacao_vencida(solicitacao, agora=None):
    prazo = prazo_solicitacao(solicitacao)
    return bool(
        prazo is not None
        and solicitacao.status == SolicitacaoTitular.Status.PENDENTE
        and prazo < (agora or timezone.now()))


def ciencia_marcada(dados_post):
    valor = (dados_post or {}).get(CAMPO_CIENCIA)
    return str(valor or "").strip().lower() in (
        "on", "1", "true", "sim", "yes")


def _ultima_ciencia(usuario_id=None, academia_id=None, papel="",
                   cod_registro=None, usando=None):
    if not usuario_id or not tabelas_disponiveis():
        return None
    return (ConsentimentoTitular.objects.using(usando or alias())
            .filter(usuario_id=usuario_id, academia_id=academia_id,
                    papel=papel or "", cod_registro=cod_registro,
                    tipo="privacidade_termos",
                    versao=versao_textos())
            .order_by("-criado_em", "-id").first())


def ciencia_vigente(usuario_id=None, academia_id=None, papel="",
                    cod_registro=None, usando=None):
    """Ciencia vigente da versao atual, ou None.

    Ciencia nao se pede duas vezes. Se a ultima decisao desta
    versao foi revogacao, ela governa: um aceite antigo nao
    ressuscita. Versao nova dos textos nao encontra registro e
    a ciencia e pedida outra vez.
    """
    ultima = _ultima_ciencia(
        usuario_id=usuario_id, academia_id=academia_id,
        papel=papel, cod_registro=cod_registro, usando=usando)
    return ultima if ultima is not None and ultima.aceito else None


def registrar_consentimento(usuario, origem, academia_id=None,
                            papel="", cod_registro=None,
                            aceito=True, usando=None):
    """Grava a ciencia sem duplicar a mesma decisao vigente.

    A linha da conta e travada quando existe, serializando dois
    salvamentos simultaneos do mesmo titular. Revogar cria
    registro novo; aceitar de novo depois da revogacao tambem.
    """
    uso = usando or alias()
    usuario_id = getattr(usuario, "pk", None)
    with transaction.atomic(using=uso):
        if usuario_id:
            from django.contrib.auth import get_user_model
            # Trava de serializacao; conta recem-criada na mesma
            # transacao tambem e visivel aqui.
            list(get_user_model().objects.using(uso)
                 .select_for_update().filter(pk=usuario_id)
                 .values_list("pk", flat=True))
        ultima = _ultima_ciencia(
            usuario_id=usuario_id, academia_id=academia_id,
            papel=papel, cod_registro=cod_registro, usando=uso)
        if ultima is not None and \
                bool(ultima.aceito) is bool(aceito):
            return ultima
        return ConsentimentoTitular.objects.using(uso).create(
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
    """Linhas como dict serializavel, Decimal exato via Cast."""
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
    if papel not in ("aluno", "instrutor") or not codigo:
        return None
    modelo, pk = ((AlunoEspelho, "cod_aluno") if papel == "aluno"
                  else (InstrutorEspelho, "cod_instrutor"))
    consulta = modelo.objects.using(alias()).filter(**{pk: codigo})
    if papel == "instrutor" and not \
            leituras_orm.coluna_sobrenome_instrutor_existe():
        consulta = consulta.defer("sobrenome")
    registro = consulta.first()
    if papel == "instrutor":
        leituras_orm.marcar_sobrenome_instrutor_ausente(registro)
    if registro is None:
        return None
    # Tenant e obrigatorio: legado sem academia nao entra em
    # exportacao/exclusao de uma academia por chute.
    if academia_id is None or registro.academia_id != academia_id:
        return None
    return registro


def _usuario_id_registro(papel, registro):
    return (registro.id_auth if papel == "aluno"
            else registro.id_auth_id)


def _conta_exportavel(usuario_id, uso):
    if not usuario_id:
        return None
    from django.contrib.auth import get_user_model
    usuario = (get_user_model().objects.using(uso)
               .filter(pk=usuario_id).first())
    if usuario is None:
        return None
    return _linha(usuario, (
        "username", "email", "first_name", "last_name",
        "is_active", "date_joined", "last_login"))


def _solicitacao_exportavel(solicitacao):
    linha = _linha(solicitacao, (
        "tipo", "status", "motivo", "decisao_motivo",
        "criado_em", "decidido_em", "concluido_em"))
    prazo = prazo_solicitacao(solicitacao)
    linha["prazo_resposta"] = prazo.isoformat() if prazo else None
    linha["prazo_vencido"] = solicitacao_vencida(solicitacao)
    return linha


def exportar_titular(papel, codigo, academia_id):
    """Dados do proprio titular, tenant em todos os filhos."""
    registro = _registro_titular(papel, codigo, academia_id)
    if registro is None:
        raise ErroLgpd("Cadastro nao encontrado na sua academia.")
    uso = alias()
    usuario_id = _usuario_id_registro(papel, registro)
    dados = {
        "exportado_em": timezone.now().isoformat(),
        "versao_privacidade": versao_textos(),
        "prazo_solicitacao_dias": prazo_solicitacao_dias(),
        "papel": papel,
        "academia_id": academia_id,
        "conta": _conta_exportavel(usuario_id, uso),
    }
    if papel == "aluno":
        dados["cadastro"] = _linha(registro, (
            "cod_aluno", "nome", "sobrenome", "documento",
            "email", "telefone", "data_nascimento", "sexo",
            "status", "observacoes", "cod_instrutor_id",
            "cod_plano_id", "codigo_origem"))
        planos = _linhas(
            PlanoEspelho.objects.using(uso).filter(
                pk=registro.cod_plano_id, academia_id=academia_id),
            ("id", "nome", "valor_mensal", "duracao_meses",
             "matricula", "condicoes")) \
            if registro.cod_plano_id else []
        dados["plano"] = planos[0] if planos else None
        dados["pagamentos"] = _linhas(
            PagamentoEspelho.objects.using(uso).filter(
                aluno_id=codigo, academia_id=academia_id)
            .order_by("id"),
            ("id", "email", "valor", "status", "mp_payment_id",
             "criado_em", "atualizado_em", "data_pagamento"))
        treinos = list(TreinoEspelho.objects.using(uso).filter(
            cod_aluno_id=codigo, academia_id=academia_id)
            .order_by("cod_treino"))
        dados["treinos"] = [
            _linha(t, ("cod_treino", "tipo_treino", "objetivo",
                       "observacoes", "data_inicio", "data_final",
                       "conclusao", "dia_semana", "criado_em",
                       "cod_instrutor_id"))
            for t in treinos]
        dados["exercicios"] = [
            _linha(e, ("cod_exercicio", "cod_treino_id",
                       "exercicio", "serie", "repeticao",
                       "intervalo", "carga", "concluido"))
            for e in ExercicioEspelho.objects.using(uso).filter(
                cod_treino_id__in=[t.cod_treino for t in treinos],
                academia_id=academia_id).order_by("cod_exercicio")]
        dados["avaliacoes"] = _linhas(
            AvaliacaoFisicaEspelho.objects.using(uso).filter(
                cod_aluno_id=codigo, academia_id=academia_id)
            .order_by("id"),
            ("id", "cod_instrutor_id", "data_avaliacao", "peso",
             "altura", "imc", "meta", "validade_ate",
             "observacoes"))
        dados["aulas_experimentais_convertidas"] = [
            _linha(a, ("id", "nome", "email", "telefone", "tipo",
                       "cod_plano_interesse", "cod_instrutor",
                       "data_aula", "hora_aula", "objetivo",
                       "observacoes", "status", "criado_em",
                       "convertida_em"))
            for a in AulaExperimentalEspelho.objects.using(uso)
            .filter(cod_aluno_convertido=codigo,
                    academia_id=academia_id).order_by("id")]
    else:
        campos_i = ["cod_instrutor", "nome"]
        if leituras_orm.coluna_sobrenome_instrutor_existe():
            campos_i.append("sobrenome")
        campos_i += ["num_confef", "telefone", "funcao",
                     "data_admissao", "status", "email",
                     "codigo_origem"]
        dados["cadastro"] = _linha(registro, tuple(campos_i))
        # Minimizacao: aluno vinculado e dado de outra pessoa;
        # exporta o vinculo, nao nome/documento/contato dele.
        dados["alunos_vinculados"] = [
            _linha(a, ("cod_aluno", "status", "cod_plano_id"))
            for a in AlunoEspelho.objects.using(uso).filter(
                cod_instrutor_id=codigo, academia_id=academia_id)
            .order_by("cod_aluno")]
        dados["treinos_realizados"] = [
            _linha(t, ("cod_treino", "cod_aluno_id", "tipo_treino",
                       "data_inicio",
                       "data_final", "conclusao", "dia_semana",
                       "criado_em"))
            for t in TreinoEspelho.objects.using(uso).filter(
                cod_instrutor_id=codigo, academia_id=academia_id)
            .order_by("cod_treino")]
        dados["avaliacoes_realizadas"] = _linhas(
            AvaliacaoFisicaEspelho.objects.using(uso).filter(
                cod_instrutor_id=codigo, academia_id=academia_id)
            .order_by("id"),
            # S03: medida de saude e do aluno, nao do instrutor;
            # exporta so que a avaliacao existiu e a validade.
            ("id", "cod_aluno_id", "data_avaliacao",
             "validade_ate"))
        # Visitante e outra pessoa: sem nome/contato dele.
        dados["aulas_experimentais"] = [
            _linha(a, ("id", "tipo", "cod_plano_interesse",
                       "data_aula", "hora_aula", "status",
                       "criado_em", "presenca_registrada_em",
                       "cod_aluno_convertido", "convertida_em"))
            for a in AulaExperimentalEspelho.objects.using(uso)
            .filter(cod_instrutor=codigo, academia_id=academia_id)
            .order_by("id")]
    # Foto: metadados apenas, nunca os bytes no export.
    foto = imagens.metadado(
        academia_id, imagens.TIPO_POR_PAPEL[papel], codigo)
    dados["foto_perfil"] = foto or {"presente": False}
    # Dispositivos: metadados minimizados, nunca hashes/tokens.
    dados["dispositivos_confiaveis"] = []
    if usuario_id and dispositivos.disponivel():
        dados["dispositivos_confiaveis"] = [
            _linha(d, ("papel", "rotulo", "ultimo_step_up_em",
                       "ultimo_uso_em", "revogado_em", "expira_em",
                       "criado_em"))
            for d in DispositivoConfiavel.objects.using(uso).filter(
                usuario_id=usuario_id, academia_id=academia_id,
                papel=papel).order_by("id")]
    dados["notificacoes"] = [
        _linha(n, ("id", "tipo", "titulo", "mensagem", "lida",
                   "lida_em", "criado_em", "ator_papel",
                   "ator_nome", "entidade", "entidade_codigo"))
        for n in NotificacaoEspelho.objects.using(uso).filter(
            destinatario_papel=papel, destinatario_codigo=codigo,
            academia_id=academia_id).order_by("id")]
    dados["conferencia_cadastro"] = [
        _linha(c, ("estado", "campos_pendentes", "divergencia",
                   "documento_pendente", "telefone_pendente",
                   "email_pendente", "completado_em", "ok_em",
                   "validado_em", "criado_em", "atualizado_em"))
        for c in ConferenciaCadastro.objects.using(uso).filter(
            academia_id=academia_id, papel=papel,
            cod_registro=codigo).order_by("id")]
    # Convite sem token/hash: hash e credencial, nao dado util
    # para o titular e nao sai na exportacao.
    dados["convites_primeiro_acesso"] = [
        _linha(c, ("nome", "email", "status", "expira_em",
                   "enviado_em", "aceito_em", "criado_em"))
        for c in ConvitePrimeiroAcesso.objects.using(uso).filter(
            academia_id=academia_id, papel=papel,
            cod_registro=codigo).order_by("id")]
    dados["itens_importacao"] = [
        _linha(i, ("lote_id", "codigo_origem", "acao",
                   "dados_iniciais", "criado_em"))
        for i in ItemImportacao.objects.using(uso).filter(
            academia_id=academia_id, entidade=papel,
            cod_registro=codigo).order_by("id")]
    auditoria = AuditoriaPlataforma.objects.using(uso).filter(
        academia_id=academia_id).filter(
            Q(entidade=papel, entidade_id=str(codigo))
            | (Q(ator_id=usuario_id) if usuario_id else Q(pk=None)))
    dados["auditoria"] = [
        _linha(a, ("acao", "entidade", "entidade_id", "detalhes",
                   "ator_rotulo", "criado_em"))
        for a in auditoria.order_by("id")]
    if tabelas_disponiveis():
        dados["consentimentos"] = [
            _linha(c, ("tipo", "versao", "aceito", "origem",
                       "ator_rotulo", "criado_em"))
            for c in ConsentimentoTitular.objects.using(uso).filter(
                papel=papel, cod_registro=codigo,
                academia_id=academia_id).order_by("id")]
        dados["solicitacoes"] = [
            _solicitacao_exportavel(s)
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
    """Dados da academia do admin, somente dela, sem hashes."""
    uso = alias()
    academia_id = academia.pk
    dados = {
        "exportado_em": timezone.now().isoformat(),
        "versao_privacidade": versao_textos(),
        "prazo_solicitacao_dias": prazo_solicitacao_dias(),
        "academia": {
            "id": academia.pk, "nome": academia.nome,
            "slug": academia.slug, "documento": academia.documento,
            "nome_responsavel": academia.nome_responsavel,
            "email_responsavel": academia.email_responsavel,
            "telefone": academia.telefone,
            "status": academia.status,
            "plano_saas": academia.plano_saas,
        },
        "instrutores": [
            _linha(i, tuple(
                ["cod_instrutor", "nome"] +
                (["sobrenome"] if
                 leituras_orm.coluna_sobrenome_instrutor_existe()
                 else []) +
                ["num_confef", "telefone", "funcao", "status",
                 "email", "codigo_origem"]))
            for i in _instrutores_academia(uso, academia_id)],
        "planos": _linhas(
            PlanoEspelho.objects.using(uso).filter(
                academia_id=academia_id).order_by("id"),
            ("id", "nome", "valor_mensal", "duracao_meses",
             "matricula", "condicoes", "codigo_origem")),
        "alunos": [
            _linha(a, ("cod_aluno", "nome", "sobrenome",
                       "documento", "email", "telefone",
                       "data_nascimento", "sexo", "status",
                       "observacoes", "cod_instrutor_id",
                       "cod_plano_id", "codigo_origem"))
            for a in AlunoEspelho.objects.using(uso).filter(
                academia_id=academia_id).order_by("cod_aluno")],
        "pagamentos": _linhas(
            PagamentoEspelho.objects.using(uso).filter(
                academia_id=academia_id).order_by("id"),
            ("id", "aluno_id", "email", "valor", "status",
             "mp_payment_id", "criado_em", "atualizado_em",
             "data_pagamento")),
        "treinos": [
            _linha(t, ("cod_treino", "cod_aluno_id",
                       "cod_instrutor_id", "tipo_treino",
                       "objetivo", "observacoes", "data_inicio",
                       "data_final", "conclusao", "dia_semana",
                       "criado_em"))
            for t in TreinoEspelho.objects.using(uso).filter(
                academia_id=academia_id).order_by("cod_treino")],
        "avaliacoes": _linhas(
            AvaliacaoFisicaEspelho.objects.using(uso).filter(
                academia_id=academia_id).order_by("id"),
            ("id", "cod_aluno_id", "cod_instrutor_id",
             "data_avaliacao", "peso", "altura", "imc", "meta",
             "validade_ate", "observacoes")),
        "aulas_experimentais": [
            _linha(a, ("id", "nome", "email", "telefone", "tipo",
                       "cod_plano_interesse", "cod_instrutor",
                       "data_aula", "hora_aula", "objetivo",
                       "observacoes", "status", "criado_em",
                       "cod_aluno_convertido", "convertida_em"))
            for a in AulaExperimentalEspelho.objects.using(uso)
            .filter(academia_id=academia_id).order_by("id")],
        "notificacoes": [
            _linha(n, ("id", "destinatario_papel",
                       "destinatario_codigo", "tipo", "titulo",
                       "mensagem", "lida", "criado_em",
                       "ator_papel", "ator_nome", "entidade",
                       "entidade_codigo"))
            for n in NotificacaoEspelho.objects.using(uso).filter(
                academia_id=academia_id).order_by("id")],
        "conferencias_cadastro": [
            _linha(c, ("papel", "cod_registro", "estado",
                       "campos_pendentes", "divergencia",
                       "criado_em", "atualizado_em"))
            for c in ConferenciaCadastro.objects.using(uso).filter(
                academia_id=academia_id).order_by("id")],
        "convites_primeiro_acesso": [
            _linha(c, ("papel", "cod_registro", "nome", "email",
                       "status", "expira_em", "enviado_em",
                       "aceito_em", "criado_em"))
            for c in ConvitePrimeiroAcesso.objects.using(uso)
            .filter(academia_id=academia_id).order_by("id")],
        "lotes_importacao": [
            _linha(lote, ("id", "ator_rotulo", "nome_arquivo",
                          "status", "contagens", "conferencia",
                          "criado_em", "desfeito_em"))
            for lote in LoteImportacao.objects.using(uso).filter(
                academia_id=academia_id).order_by("id")],
        "auditoria": [
            _linha(a, ("acao", "entidade", "entidade_id",
                       "detalhes", "ator_rotulo", "criado_em"))
            for a in AuditoriaPlataforma.objects.using(uso).filter(
                academia_id=academia_id).order_by("id")],
        # Logo e fotos: metadados apenas, nunca os bytes.
        "imagens": imagens.metadados_da_academia(academia_id),
    }
    if tabelas_disponiveis():
        dados["consentimentos"] = [
            _linha(c, ("papel", "cod_registro", "tipo", "versao",
                       "aceito", "origem", "ator_rotulo",
                       "criado_em"))
            for c in ConsentimentoTitular.objects.using(uso).filter(
                academia_id=academia_id).order_by("id")]
        dados["solicitacoes"] = [
            {**_solicitacao_exportavel(s), "papel": s.papel,
             "cod_registro": s.cod_registro}
            for s in SolicitacaoTitular.objects.using(uso).filter(
                academia_id=academia_id).order_by("id")]
    return dados


def para_json(dados):
    return json.dumps(dados, ensure_ascii=False, indent=2,
                      default=str)


def _celula_csv_segura(valor):
    texto = "" if valor is None else str(valor)
    # Formula injection: planilha nao executa celula do export.
    if texto.lstrip()[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + texto
    return texto


def para_csv(dados):
    """CSV achatado e neutralizado: secao;campo;valor."""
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
            escritor.writerow([
                _celula_csv_segura(secao), "",
                _celula_csv_segura(valor)])

    despejar("", dados)
    return saida.getvalue()


def solicitar_exclusao(academia, papel, codigo, usuario,
                       motivo=""):
    """Registra o pedido com prazo; nada e apagado neste passo."""
    if not tabelas_disponiveis():
        raise ErroLgpd(MENSAGEM_AGUARDA_0009)
    if _registro_titular(papel, codigo, academia.pk) is None:
        raise ErroLgpd("Cadastro nao encontrado na sua academia.")
    uso = alias()
    try:
        with transaction.atomic(using=uso):
            # Serializa pedidos do mesmo registro; a constraint
            # de pendente unica e a segunda trava.
            modelo = (AlunoEspelho if papel == "aluno"
                      else InstrutorEspelho)
            pk = "cod_aluno" if papel == "aluno" else "cod_instrutor"
            list(modelo.objects.using(uso).select_for_update()
                 .filter(**{pk: codigo, "academia_id": academia.pk})
                 .values_list(pk, flat=True))
            existente = (SolicitacaoTitular.objects.using(uso)
                         .select_for_update().filter(
                             academia=academia, papel=papel,
                             cod_registro=codigo,
                             tipo=SolicitacaoTitular.Tipo.EXCLUSAO,
                             status=SolicitacaoTitular.Status.PENDENTE)
                         .first())
            if existente is not None:
                return existente, False
            solicitacao = SolicitacaoTitular.objects.using(
                uso).create(
                    academia=academia, solicitante=usuario,
                    papel=papel, cod_registro=codigo,
                    motivo=(motivo or "")[:2000])
            AuditoriaPlataforma.objects.using(uso).create(
                academia=academia, ator=usuario,
                ator_rotulo=getattr(usuario, "username", "") or "",
                acao="lgpd_exclusao_solicitada", entidade=papel,
                entidade_id=str(codigo),
                detalhes={
                    "solicitacao_id": solicitacao.pk,
                    "prazo_resposta": prazo_solicitacao(
                        solicitacao).isoformat(),
                    "prazo_dias": prazo_solicitacao_dias(),
                })
            return solicitacao, True
    except IntegrityError:
        existente = SolicitacaoTitular.objects.using(uso).filter(
            academia=academia, papel=papel, cod_registro=codigo,
            tipo=SolicitacaoTitular.Tipo.EXCLUSAO,
            status=SolicitacaoTitular.Status.PENDENTE).first()
        if existente is not None:
            return existente, False
        raise


def _email_anonimo(papel, codigo):
    return f"anonimizado-{papel}-{codigo}@removido.erpway.local"


def _identificadores(papel, registro, usuario):
    nome = (getattr(registro, "nome", "") or "").strip()
    sobrenome = (getattr(registro, "sobrenome", "") or "").strip()
    valores = [
        nome, sobrenome, f"{nome} {sobrenome}".strip(),
        getattr(registro, "email", "") or "",
        getattr(registro, "documento", "") or "",
        getattr(registro, "telefone", "") or "",
        getattr(registro, "foto", "") or "",
        getattr(registro, "codigo_origem", "") or "",
        getattr(usuario, "username", "") or "",
        getattr(usuario, "email", "") or "",
        getattr(usuario, "first_name", "") or "",
        getattr(usuario, "last_name", "") or "",
    ]
    if papel == "instrutor":
        valores.append(getattr(registro, "num_confef", "") or "")
    unicos = []
    for valor in valores:
        texto = str(valor).strip()
        if len(texto) >= 3 and texto.lower() not in (
                ROTULO_ANONIMO.lower(),) and \
                texto not in unicos:
            unicos.append(texto)
            digitos = re.sub(r"\D", "", texto)
            if len(digitos) >= 8 and digitos not in unicos:
                unicos.append(digitos)
    # Maior primeiro: nome completo antes das partes.
    return sorted(unicos, key=len, reverse=True)


def _limpar_texto(texto, identificadores):
    if not isinstance(texto, str) or not texto:
        return texto
    limpo = texto
    for identificador in identificadores:
        limpo = re.sub(re.escape(identificador), ROTULO_ANONIMO,
                       limpo, flags=re.IGNORECASE)
    return limpo


_CHAVES_SENSIVEIS = {
    "nome", "sobrenome", "nome_completo", "email", "documento",
    "cpf", "telefone", "username", "usuario", "ator_rotulo",
    "motivo", "decisao_motivo", "foto", "foto_url",
    "codigo_origem", "num_confef", "nome_responsavel",
    "email_responsavel", "nome_arquivo",
}


def _limpar_json(valor, identificadores, chave=""):
    if chave.lower() in _CHAVES_SENSIVEIS:
        if isinstance(valor, str) and valor:
            return ROTULO_ANONIMO
        return valor
    if isinstance(valor, dict):
        return {
            _limpar_texto(str(k), identificadores):
                _limpar_json(v, identificadores, str(k))
            for k, v in valor.items()}
    if isinstance(valor, list):
        return [_limpar_json(item, identificadores)
                for item in valor]
    if isinstance(valor, str):
        return _limpar_texto(valor, identificadores)
    return valor


def _contem_identificador(valor, identificadores):
    if isinstance(valor, dict):
        return any(
            _contem_identificador(k, identificadores)
            or _contem_identificador(v, identificadores)
            for k, v in valor.items())
    if isinstance(valor, (list, tuple)):
        return any(_contem_identificador(item, identificadores)
                   for item in valor)
    if not isinstance(valor, str):
        return False
    texto = valor.lower()
    return any(identificador.lower() in texto
               for identificador in identificadores)


def _atualizar(contagens, rotulo, consulta, **campos):
    total = consulta.update(**campos)
    contagens[rotulo] = contagens.get(rotulo, 0) + total
    return total


def _limpar_linhas(contagens, nome, consulta, campos,
                  identificadores, uso):
    """Limpa texto livre linha a linha, contando o que mudou."""
    total = 0
    # So pk + campos de texto: carregar o objeto inteiro puxa
    # Decimal espelhado e bytea que a varredura nao precisa.
    for linha in consulta.values("pk", *campos):
        mudancas = {}
        for campo in campos:
            atual = linha.get(campo)
            if isinstance(atual, (dict, list)):
                novo = _limpar_json(atual, identificadores, campo)
            else:
                novo = _limpar_texto(atual, identificadores)
            if novo != atual:
                mudancas[campo] = novo
        if mudancas:
            total += consulta.model.objects.using(uso).filter(
                pk=linha["pk"]).update(**mudancas)
    contagens[nome] = contagens.get(nome, 0) + total
    return total


def _hash_invalido():
    return hashlib.sha256(
        secrets.token_bytes(32)).hexdigest()


def registro_anonimizado(registro):
    """Estado terminal S04: cadastro anonimizado nao volta."""
    email = str(getattr(registro, "email", "") or "")
    return (getattr(registro, "nome", "") == ROTULO_ANONIMO
            and email.endswith("@removido.erpway.local"))


def _cancelar_pix_pendentes(codigo, academia_id, uso):
    """Cancela no provedor os Pix pendentes do aluno (S04)."""
    pendentes = list(PagamentoEspelho.objects.using(uso).filter(
        aluno_id=codigo, academia_id=academia_id)
        .exclude(mp_payment_id__isnull=True)
        .exclude(mp_payment_id="")
        .values_list("mp_payment_id", "status"))
    cancelados = 0
    for mp_id, status in pendentes:
        if str(status or "").lower() not in (
                "pending", "in_process", "pendente"):
            continue
        from ..pagamentos.servicos import (
            _cancelar_pix_no_mercado_pago)
        ok, _final = _cancelar_pix_no_mercado_pago(mp_id)
        if not ok:
            raise ErroLgpd(
                "Pix pendente nao foi cancelado no provedor; "
                "nada foi concluido.")
        cancelados += 1
    return cancelados


def _anonimizar(solicitacao):
    """Anonimiza com varredura completa e rowcounts conferidos."""
    uso = alias()
    papel, codigo = solicitacao.papel, solicitacao.cod_registro
    academia_id = solicitacao.academia_id
    registro = _registro_titular(papel, codigo, academia_id)
    if registro is None:
        raise ErroLgpd(
            "Cadastro nao encontrado na academia da solicitacao.")
    email_anonimo = _email_anonimo(papel, codigo)
    usuario_id = _usuario_id_registro(papel, registro)
    usuario = None
    if usuario_id:
        from django.contrib.auth import get_user_model
        usuario = (get_user_model().objects.using(uso)
                   .filter(pk=usuario_id).first())
    identificadores = _identificadores(papel, registro, usuario)
    contagens = {}
    # S04: trava conferencia e registro na mesma ordem do
    # onboarding (conferencia -> registro) antes de varrer, para
    # completar cadastro concorrente nao regravar depois.
    ConferenciaCadastro.objects.using(uso).select_for_update(
    ).filter(academia_id=academia_id, papel=papel,
             cod_registro=codigo).first()
    _modelo_reg = AlunoEspelho if papel == "aluno" \
        else InstrutorEspelho
    _pk_reg = "cod_aluno" if papel == "aluno" else "cod_instrutor"
    _modelo_reg.objects.using(uso).select_for_update().filter(
        **{_pk_reg: codigo}, academia_id=academia_id).first()
    if papel == "aluno":
        contagens["pix_pendentes_cancelados"] = \
            _cancelar_pix_pendentes(codigo, academia_id, uso)

    # Registro principal: exatamente uma linha, senao desfaz.
    if papel == "aluno":
        total = _atualizar(
            contagens, "cadastro",
            AlunoEspelho.objects.using(uso).filter(
                cod_aluno=codigo, academia_id=academia_id),
            nome=ROTULO_ANONIMO, sobrenome="", documento=None,
            email=email_anonimo, telefone=None, foto=None,
            data_nascimento=None, sexo=None, observacoes="",
            status="false", id_auth=None, codigo_origem=None)
        _atualizar(
            contagens, "pagamentos",
            PagamentoEspelho.objects.using(uso).filter(
                aluno_id=codigo, academia_id=academia_id),
            email=email_anonimo, qr_code=None, qr_code_base64=None)
        _atualizar(
            contagens, "avaliacoes",
            AvaliacaoFisicaEspelho.objects.using(uso).filter(
                cod_aluno_id=codigo, academia_id=academia_id),
            observacoes="")
        _atualizar(
            contagens, "treinos",
            TreinoEspelho.objects.using(uso).filter(
                cod_aluno_id=codigo, academia_id=academia_id),
            objetivo="", observacoes="")
        treino_ids = list(TreinoEspelho.objects.using(uso).filter(
            cod_aluno_id=codigo, academia_id=academia_id)
            .values_list("cod_treino", flat=True))
        _limpar_linhas(
            contagens, "exercicios",
            ExercicioEspelho.objects.using(uso).filter(
                cod_treino_id__in=treino_ids,
                academia_id=academia_id),
            ("exercicio", "intervalo"), identificadores, uso)
        _atualizar(
            contagens, "aulas_experimentais",
            AulaExperimentalEspelho.objects.using(uso).filter(
                cod_aluno_convertido=codigo,
                academia_id=academia_id),
            nome=ROTULO_ANONIMO, email=email_anonimo,
            telefone=None, objetivo="", observacoes="")
    else:
        campos_anon = {}
        if leituras_orm.coluna_sobrenome_instrutor_existe():
            campos_anon["sobrenome"] = ""
        total = _atualizar(
            contagens, "cadastro",
            InstrutorEspelho.objects.using(uso).filter(
                cod_instrutor=codigo, academia_id=academia_id),
            nome=ROTULO_ANONIMO, **campos_anon, num_confef="",
            telefone="", email=email_anonimo, status=False,
            id_auth=None, codigo_origem=None)
        _atualizar(
            contagens, "avaliacoes",
            AvaliacaoFisicaEspelho.objects.using(uso).filter(
                cod_instrutor_id=codigo, academia_id=academia_id),
            observacoes="")
        _atualizar(
            contagens, "treinos",
            TreinoEspelho.objects.using(uso).filter(
                cod_instrutor_id=codigo, academia_id=academia_id),
            objetivo="", observacoes="")
    if total != 1:
        raise ErroLgpd(
            "Anonimizacao nao atingiu exatamente um cadastro; "
            "nada foi concluido.")

    # Aula experimental: presenca registrada por ele e textos
    # livres com o nome dele, sem apagar dado do visitante.
    _limpar_linhas(
        contagens, "aulas_texto_livre",
        AulaExperimentalEspelho.objects.using(uso).filter(
            academia_id=academia_id),
        ("nome", "email", "telefone", "objetivo", "observacoes",
         "presenca_registrada_por"), identificadores, uso)
    _limpar_linhas(
        contagens, "planos_texto_livre",
        PlanoEspelho.objects.using(uso).filter(
            academia_id=academia_id),
        ("nome", "condicoes"), identificadores, uso)

    # Notificacoes dele somem; as dos outros perdem o nome dele.
    apagadas, _ = NotificacaoEspelho.objects.using(uso).filter(
        academia_id=academia_id, destinatario_papel=papel,
        destinatario_codigo=codigo).delete()
    contagens["notificacoes_removidas"] = apagadas
    _atualizar(
        contagens, "notificacoes_ator",
        NotificacaoEspelho.objects.using(uso).filter(
            academia_id=academia_id, ator_papel=papel,
            ator_codigo=codigo),
        ator_nome=ROTULO_ANONIMO)
    _limpar_linhas(
        contagens, "notificacoes_texto_livre",
        NotificacaoEspelho.objects.using(uso).filter(
            academia_id=academia_id),
        ("titulo", "mensagem", "ator_nome"), identificadores, uso)

    _atualizar(
        contagens, "conferencia",
        ConferenciaCadastro.objects.using(uso).filter(
            academia_id=academia_id, papel=papel,
            cod_registro=codigo),
        documento_pendente="", telefone_pendente="",
        email_pendente="", divergencia="", campos_pendentes=[])
    if usuario_id:
        for campo in ("completado_por", "ok_por", "validado_por"):
            _atualizar(
                contagens, "conferencia_autor",
                ConferenciaCadastro.objects.using(uso).filter(
                    academia_id=academia_id,
                    **{f"{campo}_id": usuario_id}),
                **{campo: None})

    # Convites: nome/e-mail fora e hash trocado por invalido,
    # para o link antigo nunca voltar a valer.
    for convite in ConvitePrimeiroAcesso.objects.using(uso).filter(
            academia_id=academia_id, papel=papel,
            cod_registro=codigo):
        mudancas = {
            "nome": "", "email": email_anonimo,
            "token_hash": _hash_invalido(),
        }
        if convite.status == ConvitePrimeiroAcesso.Status.PENDENTE:
            mudancas["status"] = \
                ConvitePrimeiroAcesso.Status.REVOGADO
        if usuario_id and convite.aceito_por_id == usuario_id:
            mudancas["aceito_por"] = None
        if usuario_id and convite.criado_por_id == usuario_id:
            mudancas["criado_por"] = None
        contagens["convites_primeiro_acesso"] = \
            contagens.get("convites_primeiro_acesso", 0) + \
            ConvitePrimeiroAcesso.objects.using(uso).filter(
                pk=convite.pk).update(**mudancas)
    emails_titular = {
        valor.lower() for valor in identificadores if "@" in valor}
    for convite in ConviteAcademia.objects.using(uso).filter(
            academia_id=academia_id):
        if convite.email.lower() not in emails_titular and not (
                usuario_id and usuario_id in (
                    convite.aceito_por_id, convite.criado_por_id)):
            continue
        mudancas = {"token_hash": _hash_invalido()}
        if convite.email.lower() in emails_titular:
            mudancas["email"] = email_anonimo
            if convite.status == ConviteAcademia.Status.PENDENTE:
                mudancas["status"] = ConviteAcademia.Status.REVOGADO
        if usuario_id and convite.aceito_por_id == usuario_id:
            mudancas["aceito_por"] = None
        if usuario_id and convite.criado_por_id == usuario_id:
            mudancas["criado_por"] = None
        contagens["convites_academia"] = \
            contagens.get("convites_academia", 0) + \
            ConviteAcademia.objects.using(uso).filter(
                pk=convite.pk).update(**mudancas)

    # Consentimento/solicitacao: prova fica, identificador sai.
    _atualizar(
        contagens, "consentimentos",
        ConsentimentoTitular.objects.using(uso).filter(
            academia_id=academia_id, papel=papel,
            cod_registro=codigo),
        ator_rotulo=ROTULO_ANONIMO, usuario=None)
    if usuario_id:
        _atualizar(
            contagens, "consentimentos_conta",
            ConsentimentoTitular.objects.using(uso).filter(
                usuario_id=usuario_id),
            ator_rotulo=ROTULO_ANONIMO, usuario=None)
    for pedido in SolicitacaoTitular.objects.using(uso).filter(
            academia_id=academia_id, papel=papel,
            cod_registro=codigo):
        mudancas = {
            "motivo": _limpar_texto(pedido.motivo, identificadores),
            "decisao_motivo": _limpar_texto(
                pedido.decisao_motivo, identificadores),
        }
        if usuario_id and pedido.solicitante_id == usuario_id:
            mudancas["solicitante"] = None
        if mudancas["motivo"] != pedido.motivo or \
                mudancas["decisao_motivo"] != pedido.decisao_motivo \
                or "solicitante" in mudancas:
            contagens["solicitacoes"] = \
                contagens.get("solicitacoes", 0) + \
                SolicitacaoTitular.objects.using(uso).filter(
                    pk=pedido.pk).update(**mudancas)

    # Auditoria: acao/data/entidade ficam, nome e detalhes saem.
    for registro_auditoria in AuditoriaPlataforma.objects.using(
            uso).filter(academia_id=academia_id):
        mudancas = {}
        rotulo = _limpar_texto(
            registro_auditoria.ator_rotulo, identificadores)
        if rotulo != registro_auditoria.ator_rotulo:
            mudancas["ator_rotulo"] = rotulo
        detalhes = _limpar_json(
            registro_auditoria.detalhes, identificadores)
        if detalhes != registro_auditoria.detalhes:
            mudancas["detalhes"] = detalhes
        if usuario_id and registro_auditoria.ator_id == usuario_id:
            mudancas["ator"] = None
            if not mudancas.get("ator_rotulo"):
                mudancas["ator_rotulo"] = ROTULO_ANONIMO
        if mudancas:
            contagens["auditoria"] = \
                contagens.get("auditoria", 0) + \
                AuditoriaPlataforma.objects.using(uso).filter(
                    pk=registro_auditoria.pk).update(**mudancas)

    # Importacao: lote/item sem nome de arquivo nem dado inicial
    # identificavel; hash do arquivo nao e dado do titular.
    for lote in LoteImportacao.objects.using(uso).filter(
            academia_id=academia_id):
        mudancas = {}
        for campo in ("ator_rotulo", "nome_arquivo"):
            novo = _limpar_texto(
                getattr(lote, campo), identificadores)
            if novo != getattr(lote, campo):
                mudancas[campo] = novo
        for campo in ("contagens", "conferencia"):
            novo = _limpar_json(
                getattr(lote, campo), identificadores, campo)
            if novo != getattr(lote, campo):
                mudancas[campo] = novo
        if usuario_id and lote.ator_id == usuario_id:
            mudancas["ator"] = None
            mudancas["ator_rotulo"] = ROTULO_ANONIMO
        if usuario_id and lote.desfeito_por_id == usuario_id:
            mudancas["desfeito_por"] = None
        if mudancas:
            contagens["lotes_importacao"] = \
                contagens.get("lotes_importacao", 0) + \
                LoteImportacao.objects.using(uso).filter(
                    pk=lote.pk).update(**mudancas)
    for item in ItemImportacao.objects.using(uso).filter(
            academia_id=academia_id, entidade=papel,
            cod_registro=codigo):
        mudancas = {
            "codigo_origem": "",
            "dados_iniciais": _limpar_json(
                item.dados_iniciais, identificadores),
        }
        contagens["itens_importacao"] = \
            contagens.get("itens_importacao", 0) + \
            ItemImportacao.objects.using(uso).filter(
                pk=item.pk).update(**mudancas)

    # Responsavel da academia, se era a mesma pessoa.
    academia = solicitacao.academia
    mudancas_academia = {}
    for campo in ("nome_responsavel", "email_responsavel",
                  "telefone"):
        novo = _limpar_texto(
            getattr(academia, campo, ""), identificadores)
        if novo != getattr(academia, campo, ""):
            mudancas_academia[campo] = (
                email_anonimo if campo == "email_responsavel"
                else novo)
    if mudancas_academia:
        from ...models_plataforma import Academia
        contagens["academia_responsavel"] = Academia.objects.using(
            uso).filter(pk=academia_id).update(**mudancas_academia)

    # Foto dele sai; logo da academia nao e dado dele e fica.
    foto_antes = imagens.metadado(
        academia_id, imagens.TIPO_POR_PAPEL[papel], codigo)
    removida = imagens.remover_sem_aviso(
        academia_id, imagens.TIPO_POR_PAPEL[papel], codigo)
    contagens["foto_removida"] = 1 if removida else 0
    if foto_antes and not removida:
        raise ErroLgpd(
            "Foto de perfil nao foi removida; nada foi concluido.")
    if imagens.metadado(
            academia_id, imagens.TIPO_POR_PAPEL[papel], codigo):
        raise ErroLgpd(
            "Foto de perfil continua presente; nada foi concluido.")

    if usuario_id:
        _atualizar(
            contagens, "vinculos",
            # S05: conta e global; vinculo em qualquer academia
            # da mesma conta tambem cai.
            VinculoAcademia.objects.using(uso).filter(
                usuario_id=usuario_id),
            ativo=False)
        # Sessoes no banco: nenhuma sessao dele sobrevive.
        if schema.tabelas_disponiveis(uso, ("django_session",)):
            from django.contrib.sessions.models import Session
            apagadas = 0
            for sessao in Session.objects.using(uso).all():
                try:
                    dados_sessao = sessao.get_decoded()
                except Exception:
                    continue
                if str(dados_sessao.get("user_id")) == \
                        str(usuario_id):
                    apagadas += Session.objects.using(uso).filter(
                        pk=sessao.pk).delete()[0]
            contagens["sessoes_removidas"] = apagadas
        if dispositivos.disponivel():
            apagados, _ = DispositivoConfiavel.objects.using(
                uso).filter(usuario_id=usuario_id).delete()
            contagens["dispositivos_removidos"] = apagados
        from django.contrib.auth import get_user_model
        total_conta = _atualizar(
            contagens, "conta",
            get_user_model().objects.using(uso).filter(
                pk=usuario_id),
            username=f"removido-{usuario_id}",
            email=email_anonimo, first_name="", last_name="",
            is_active=False, password="!anonimizado",
            last_login=None)
        if usuario is not None and total_conta != 1:
            raise ErroLgpd(
                "Conta nao foi anonimizada; nada foi concluido.")

    if usuario_id:
        # S05: cadastros da mesma conta em outra academia tambem
        # sao anonimizados, sem deixar nome/e-mail residual.
        for _modelo, _pk in ((AlunoEspelho, "cod_aluno"),
                             (InstrutorEspelho, "cod_instrutor")):
            outros = _modelo.objects.using(uso).filter(
                id_auth=usuario_id).exclude(
                    academia_id=academia_id)
            campos = {"nome": ROTULO_ANONIMO,
                      "email": email_anonimo, "id_auth": None}
            if _modelo is AlunoEspelho:
                campos.update(documento=None, telefone=None,
                              foto=None, status="false")
            else:
                campos.update(telefone="", status=False)
            contagens["cadastros_outras_academias"] = \
                contagens.get("cadastros_outras_academias", 0) + \
                outros.update(**campos)
    _verificar_sem_residuo(
        papel, codigo, academia_id, identificadores, uso)
    return contagens


def _verificar_sem_residuo(papel, codigo, academia_id,
                           identificadores, uso):
    """Ultima trava: identificador conhecido nao pode sobrar."""
    registro = _registro_titular(papel, codigo, academia_id)
    if registro is None or registro.nome != ROTULO_ANONIMO:
        raise ErroLgpd(
            "Cadastro nao ficou anonimizado; nada foi concluido.")
    textos = []
    textos += list(NotificacaoEspelho.objects.using(uso).filter(
        academia_id=academia_id).values_list(
            "titulo", "mensagem", "ator_nome"))
    textos += list(AulaExperimentalEspelho.objects.using(uso)
                   .filter(academia_id=academia_id).values_list(
                       "nome", "email", "telefone", "objetivo",
                       "observacoes", "presenca_registrada_por"))
    textos += list(ConsentimentoTitular.objects.using(uso).filter(
        academia_id=academia_id, papel=papel,
        cod_registro=codigo).values_list("ator_rotulo", flat=True))
    textos += list(SolicitacaoTitular.objects.using(uso).filter(
        academia_id=academia_id, papel=papel,
        cod_registro=codigo).values_list(
            "motivo", "decisao_motivo"))
    textos += list(ConvitePrimeiroAcesso.objects.using(uso).filter(
        academia_id=academia_id, papel=papel,
        cod_registro=codigo).values_list("nome", "email"))
    for auditoria in AuditoriaPlataforma.objects.using(uso).filter(
            academia_id=academia_id):
        textos.append((auditoria.ator_rotulo, auditoria.detalhes))
    if _contem_identificador(textos, identificadores):
        raise ErroLgpd(
            "Identificador do titular sobrou na varredura; "
            "nada foi concluido.")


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
            raise ErroLgpd("Solicitacao fora da sua academia.")
        if solicitacao.status != \
                SolicitacaoTitular.Status.PENDENTE:
            raise ErroLgpd(
                "Solicitacao ja decidida; nada foi alterado.")
        solicitacao.decisao_motivo = (motivo or "")[:2000]
        solicitacao.decidido_por = ator
        solicitacao.decidido_em = timezone.now()
        contagens = {}
        if aprovar:
            contagens = _anonimizar(solicitacao)
            # A varredura limpou motivo/decisao no banco; nao
            # regravar o texto antigo que estava em memoria.
            limpos = (SolicitacaoTitular.objects.using(uso)
                      .filter(pk=solicitacao.pk)
                      .values("motivo", "decisao_motivo").first())
            if limpos:
                solicitacao.motivo = limpos["motivo"]
                solicitacao.decisao_motivo = \
                    limpos["decisao_motivo"]
            solicitacao.solicitante = None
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
            detalhes={
                "solicitacao_id": solicitacao.pk,
                "prazo_resposta": prazo_solicitacao(
                    solicitacao).isoformat(),
                "prazo_vencido": bool(
                    solicitacao.decidido_em
                    and prazo_solicitacao(solicitacao)
                    < solicitacao.decidido_em),
                "contagens_anonimizacao": contagens,
            })
    return solicitacao
