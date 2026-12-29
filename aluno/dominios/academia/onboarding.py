"""Onboarding: completar cadastro e fila de conferencia.

Ideia de Jonathan: no primeiro acesso o aluno completa o
cadastro sem travar o uso; o instrutor da o OK nos alunos dele
(plano/treino, o que ele conhece) pelo card do aluno; o admin
valida e fecha. Dado sensivel novo (CPF, telefone, e-mail) nao
sobrescreve o confirmado: fica pendente na conferencia ate o
admin validar, com autor e data em cada passo.
"""

import re
from datetime import timedelta

from django.db import (
    DatabaseError, IntegrityError, connections, transaction)
from django.utils import timezone

from ..academia import importacao
from ..core import leituras_orm, lgpd
from ...models_espelho import AlunoEspelho, InstrutorEspelho
from ...models_plataforma import (
    AuditoriaPlataforma,
    ConferenciaCadastro,
)

ESSENCIAIS = {
    "aluno": ("nome", "telefone", "email", "documento",
              "data_nascimento"),
    "instrutor": ("nome", "telefone", "email", "num_confef",
                  "funcao"),
}


class ErroOnboarding(ValueError):
    pass


def alias():
    return importacao.alias()


def disponivel():
    return importacao.tabelas_disponiveis()


def registro(papel, codigo):
    modelo, pk = ((AlunoEspelho, "cod_aluno") if papel == "aluno"
                  else (InstrutorEspelho, "cod_instrutor"))
    consulta = modelo.objects.using(alias()).filter(
        **{pk: codigo})
    if papel == "instrutor" and not \
            leituras_orm.coluna_sobrenome_instrutor_existe():
        # Pre-0010: nao selecionar a coluna que ainda nao existe.
        consulta = consulta.defer("sobrenome")
    reg = consulta.first()
    if papel == "instrutor":
        leituras_orm.marcar_sobrenome_instrutor_ausente(reg)
    return reg


def campos_faltantes(papel, reg):
    faltantes = []
    for campo in ESSENCIAIS[papel]:
        valor = getattr(reg, campo, None)
        if campo == "email" and valor and \
                str(valor).endswith("@pendente.erpway.local"):
            valor = None
        if valor in (None, ""):
            faltantes.append(campo)
    return faltantes


def obter_ou_criar(academia, papel, codigo):
    """Conferencia do registro, criada no primeiro acesso."""
    if not disponivel() or academia is None:
        return None
    reg = registro(papel, codigo)
    if reg is None or reg.academia_id != academia.pk:
        return None
    conferencia, _ = ConferenciaCadastro.objects.using(
        alias()).get_or_create(
            academia=academia, papel=papel, cod_registro=codigo,
            defaults={
                "campos_pendentes": campos_faltantes(papel, reg)})
    return conferencia


def _travar_conferencia(academia, papel, codigo, uso):
    """Conferencia travada para transicao (H06).

    Toda transicao de estado passa por esta trava, sempre na
    mesma ordem (conferencia, depois registro): validar x
    sinalizar x completar serializam e cada um revalida o
    estado que a trava enxerga, nunca o retrato de antes.
    """
    return ConferenciaCadastro.objects.using(
        uso).select_for_update().filter(
            academia=academia, papel=papel,
            cod_registro=codigo).first()


def _travar_registro(papel, codigo, academia, uso):
    modelo, pk = ((AlunoEspelho, "cod_aluno") if papel == "aluno"
                  else (InstrutorEspelho, "cod_instrutor"))
    consulta = modelo.objects.using(uso).select_for_update(
        ).filter(**{pk: codigo}, academia_id=academia.pk)
    if papel == "instrutor" and not \
            leituras_orm.coluna_sobrenome_instrutor_existe():
        consulta = consulta.defer("sobrenome")
    reg = consulta.first()
    if papel == "instrutor":
        leituras_orm.marcar_sobrenome_instrutor_ausente(reg)
    return reg


def _auditar(academia, ator, acao, conferencia, detalhes=None):
    AuditoriaPlataforma.objects.using(alias()).create(
        academia=academia, ator=ator,
        ator_rotulo=getattr(ator, "username", "") or "",
        acao=acao, entidade="conferencia_cadastro",
        entidade_id=str(conferencia.pk),
        detalhes=detalhes or {})


def completar(academia, papel, codigo, dados, ator):
    """Aluno/instrutor completa o proprio cadastro.

    Essencial primeiro, resto pode pular (lembrete depois).
    Sensivel diferente do confirmado fica pendente; campo
    vazio/placeholder recebe o valor, marcado nao confirmado.
    """
    # Fase 6: ciencia obrigatoria ao salvar; pular nao e
    # consentimento e segue livre pelo adiar_lembrete. Ciencia
    # ja registrada na versao atual nao e pedida de novo (o
    # campo volta marcado e desabilitado, nem chega no POST).
    vigente = lgpd.ciencia_vigente(
        usuario_id=getattr(ator, "pk", None),
        academia_id=academia.pk if academia else None,
        papel=papel, cod_registro=codigo)
    if vigente is None and not lgpd.ciencia_marcada(dados):
        raise ErroOnboarding(lgpd.MENSAGEM_CIENCIA)
    if not lgpd.tabelas_disponiveis():
        raise ErroOnboarding(lgpd.MENSAGEM_AGUARDA_0009)
    conferencia = obter_ou_criar(academia, papel, codigo)
    if conferencia is None:
        raise ErroOnboarding(
            "Conferencia indisponivel (migration 0008 pendente) "
            "ou registro fora da academia.")
    uso = alias()
    with transaction.atomic(using=uso):
        # H06: trava conferencia e registro, nesta ordem, e
        # decide sobre o estado travado -- completar nao corre
        # com validar/sinalizar sobre retrato velho.
        conferencia = _travar_conferencia(
            academia, papel, codigo, uso) or conferencia
        reg = _travar_registro(papel, codigo, academia, uso)
        if reg is None:
            raise ErroOnboarding(
                "Registro fora da academia. Nada foi gravado.")
        if lgpd.registro_anonimizado(reg):
            raise ErroOnboarding(
                "Cadastro anonimizado; nada foi gravado.")
        pendentes_confirmacao = list(
            conferencia.campos_pendentes or [])
        antes = (
            reg.nome, getattr(reg, "sobrenome", None),
            getattr(reg, "data_nascimento", None),
            getattr(reg, "sexo", None),
            getattr(reg, "documento", None),
            getattr(reg, "num_confef", None),
            getattr(reg, "funcao", None),
            reg.telefone, reg.email,
            conferencia.documento_pendente,
            conferencia.telefone_pendente,
            conferencia.email_pendente)
        nome = (dados.get("nome") or "").strip()
        if nome:
            reg.nome = nome[:100]
        sobrenome = (dados.get("sobrenome") or "").strip()
        if sobrenome:
            if papel == "instrutor" and not \
                    leituras_orm.coluna_sobrenome_instrutor_existe():
                raise ErroOnboarding(
                    "O sobrenome aguarda a migration 0010 ser "
                    "aplicada. Nada foi gravado.")
            reg.sobrenome = sobrenome
        if papel == "aluno":
            nascimento = importacao._data(
                dados.get("data_nascimento"))
            if nascimento == "invalida":
                raise ErroOnboarding("Data de nascimento invalida.")
            if nascimento:
                reg.data_nascimento = nascimento
            if dados.get("sexo"):
                reg.sexo = dados["sexo"].strip()
            documento = importacao._digitos(dados.get("documento"))
            if documento:
                if not importacao._cpf_valido(documento):
                    raise ErroOnboarding("CPF invalido.")
                if documento != (reg.documento or ""):
                    conferencia.documento_pendente = documento
                    if "documento" not in pendentes_confirmacao:
                        pendentes_confirmacao.append("documento")
        else:
            if dados.get("num_confef"):
                reg.num_confef = dados["num_confef"].strip()[:100]
            if dados.get("funcao"):
                reg.funcao = dados["funcao"].strip()[:100]
        telefone = (dados.get("telefone") or "").strip()
        if telefone and telefone != (reg.telefone or ""):
            if reg.telefone:
                conferencia.telefone_pendente = telefone[:30]
            else:
                reg.telefone = telefone[:100] if papel == \
                    "instrutor" else telefone[:20]
            if "telefone" not in pendentes_confirmacao:
                pendentes_confirmacao.append("telefone")
        email = (dados.get("email") or "").strip().lower()
        if email and email != (reg.email or ""):
            if not importacao._email_valido(email):
                raise ErroOnboarding("E-mail invalido.")
            atual_placeholder = (reg.email or "").endswith(
                "@pendente.erpway.local")
            if reg.email and not atual_placeholder:
                conferencia.email_pendente = email
            else:
                modelo = AlunoEspelho if papel == "aluno" \
                    else InstrutorEspelho
                if papel == "aluno" and modelo.objects.using(
                        uso).filter(email=email).exclude(
                            cod_aluno=codigo).exists():
                    raise ErroOnboarding(
                        "Ja existe aluno com este e-mail.")
                reg.email = email
            if "email" not in pendentes_confirmacao:
                pendentes_confirmacao.append("email")
        try:
            with transaction.atomic(using=uso):
                if papel == "instrutor" and not \
                        leituras_orm.coluna_sobrenome_instrutor_existe():
                    # save() completo pediria a coluna pre-0010.
                    campos = [c.name for c in reg._meta.fields
                              if c.name not in (
                                  "cod_instrutor", "sobrenome")]
                    reg.save(using=uso, update_fields=campos)
                else:
                    reg.save(using=uso)
        except IntegrityError as exc:
            raise ErroOnboarding(
                "Ja existe aluno com este e-mail. Nada foi "
                "gravado.") from exc
        faltantes = campos_faltantes(papel, reg)
        # Sensivel informado mas aguardando admin conta como
        # completado: a fila segue, a confirmacao e do admin.
        informados = set()
        if conferencia.documento_pendente:
            informados.add("documento")
        if conferencia.telefone_pendente:
            informados.add("telefone")
        if conferencia.email_pendente:
            informados.add("email")
        restantes = [c for c in faltantes if c not in informados]
        conferencia.campos_pendentes = sorted(
            set(restantes) | set(pendentes_confirmacao))
        depois = (
            reg.nome, getattr(reg, "sobrenome", None),
            getattr(reg, "data_nascimento", None),
            getattr(reg, "sexo", None),
            getattr(reg, "documento", None),
            getattr(reg, "num_confef", None),
            getattr(reg, "funcao", None),
            reg.telefone, reg.email,
            conferencia.documento_pendente,
            conferencia.telefone_pendente,
            conferencia.email_pendente)
        mudou = depois != antes
        Estado = ConferenciaCadastro.Estado
        if conferencia.estado in (Estado.PENDENTE,
                                  Estado.SINALIZADO) \
                and not restantes:
            conferencia.estado = Estado.COMPLETADO
            conferencia.completado_por = ator
            conferencia.completado_em = timezone.now()
            conferencia.divergencia = ""
        elif mudou and conferencia.estado in (
                Estado.OK_INSTRUTOR, Estado.VALIDADO):
            # H06: dado novo depois do OK/validacao reabre a
            # fila; pendente sensivel nunca fica invisivel atras
            # de um estado fechado.
            conferencia.estado = (
                Estado.COMPLETADO if not restantes
                else Estado.PENDENTE)
            conferencia.completado_por = ator
            conferencia.completado_em = timezone.now()
            conferencia.ok_por = None
            conferencia.ok_em = None
            conferencia.validado_por = None
            conferencia.validado_em = None
            conferencia.divergencia = ""
        conferencia.save(using=uso)
        lgpd.registrar_consentimento(
            ator,
            lgpd.ConsentimentoTitular.Origem.ONBOARDING,
            academia_id=academia.pk if academia else None,
            papel=papel, cod_registro=codigo, usando=uso)
        _auditar(academia, ator, "cadastro_completado",
                 conferencia,
                 {"papel": papel, "cod_registro": codigo,
                  "restantes": restantes})
    return conferencia


def adiar_lembrete(academia, papel, codigo, ator):
    conferencia = obter_ou_criar(academia, papel, codigo)
    if conferencia is None:
        raise ErroOnboarding("Conferencia indisponivel.")
    agora = timezone.now()
    ConferenciaCadastro.objects.using(alias()).filter(
        pk=conferencia.pk, academia=academia).update(
            lembrete_adiado_em=agora, atualizado_em=agora)
    conferencia.lembrete_adiado_em = agora
    return conferencia


def ok_instrutor(academia, cod_aluno, cod_instrutor, ator):
    _conferencia_aluno(academia, cod_aluno)
    uso = alias()
    with transaction.atomic(using=uso):
        conferencia = _travar_conferencia(
            academia, "aluno", cod_aluno, uso)
        aluno = _travar_registro(
            "aluno", cod_aluno, academia, uso)
        if aluno is None or aluno.cod_instrutor_id != cod_instrutor:
            raise ErroOnboarding(
                "Aluno nao esta vinculado a este instrutor.")
        if conferencia is None or conferencia.estado != \
                ConferenciaCadastro.Estado.COMPLETADO:
            raise ErroOnboarding(
                "OK so depois de o aluno completar o cadastro. "
                "Confira o estado atual na fila.")
        conferencia.estado = \
            ConferenciaCadastro.Estado.OK_INSTRUTOR
        conferencia.ok_por = ator
        conferencia.ok_em = timezone.now()
        conferencia.divergencia = ""
        conferencia.save(using=uso)
        _auditar(academia, ator, "cadastro_ok_instrutor",
                 conferencia, {"cod_aluno": cod_aluno})
    return conferencia


def sinalizar(academia, cod_aluno, cod_instrutor, divergencia,
              ator):
    if not (divergencia or "").strip():
        raise ErroOnboarding("Descreva a divergencia.")
    _conferencia_aluno(academia, cod_aluno)
    uso = alias()
    with transaction.atomic(using=uso):
        conferencia = _travar_conferencia(
            academia, "aluno", cod_aluno, uso)
        aluno = _travar_registro(
            "aluno", cod_aluno, academia, uso)
        if aluno is None or aluno.cod_instrutor_id != cod_instrutor:
            raise ErroOnboarding(
                "Aluno nao esta vinculado a este instrutor.")
        Estado = ConferenciaCadastro.Estado
        if conferencia is None or conferencia.estado not in (
                Estado.PENDENTE, Estado.COMPLETADO,
                Estado.OK_INSTRUTOR):
            # H06: validado nao volta para sinalizado e
            # sinalizado ja esta com o admin.
            raise ErroOnboarding(
                "Este cadastro nao aceita nova divergencia "
                "neste estado. Confira a fila atualizada.")
        conferencia.estado = Estado.SINALIZADO
        conferencia.divergencia = divergencia.strip()[:1000]
        conferencia.ok_por = None
        conferencia.ok_em = None
        conferencia.save(using=uso)
        _auditar(academia, ator, "cadastro_sinalizado",
                 conferencia, {"cod_aluno": cod_aluno})
    return conferencia


def _conferencia_aluno(academia, cod_aluno):
    conferencia = obter_ou_criar(academia, "aluno", cod_aluno)
    if conferencia is None:
        raise ErroOnboarding(
            "Conferencia indisponivel ou aluno fora da academia.")
    return conferencia


def validar_admin(academia, conferencia_id, ator):
    """Admin valida e aplica o sensivel pendente."""
    uso = alias()
    with transaction.atomic(using=uso):
        # H06: trava conferencia e registro e revalida o estado
        # travado; sinalizar concorrente ou nao entra, ou entra
        # antes e esta validacao recusa com a causa.
        conferencia = ConferenciaCadastro.objects.using(
            uso).select_for_update().filter(
                pk=conferencia_id, academia=academia).first()
        if conferencia is None:
            raise ErroOnboarding("Conferencia fora da academia.")
        if conferencia.estado == \
                ConferenciaCadastro.Estado.SINALIZADO:
            raise ErroOnboarding(
                "Divergencia sinalizada: resolva ou devolva "
                "antes de validar.")
        if conferencia.estado not in (
                ConferenciaCadastro.Estado.OK_INSTRUTOR,
                ConferenciaCadastro.Estado.COMPLETADO):
            raise ErroOnboarding(
                "So valida cadastro completado e com OK do "
                "instrutor (aluno) ou completado (instrutor). "
                "Confira o estado atual na fila.")
        if conferencia.papel == "aluno" and conferencia.estado != \
                ConferenciaCadastro.Estado.OK_INSTRUTOR:
            raise ErroOnboarding(
                "Aluno precisa do OK do instrutor antes da "
                "validacao do admin.")
        reg = _travar_registro(
            conferencia.papel, conferencia.cod_registro,
            academia, uso)
        if reg is None:
            raise ErroOnboarding("Registro nao encontrado.")
        if conferencia.documento_pendente:
            if AlunoEspelho.objects.using(uso).filter(
                    documento=conferencia.documento_pendente
                    ).exclude(
                        cod_aluno=conferencia.cod_registro).exists():
                raise ErroOnboarding(
                    "CPF pendente ja existe em outro aluno.")
            reg.documento = conferencia.documento_pendente
        if conferencia.telefone_pendente:
            reg.telefone = conferencia.telefone_pendente[:20] \
                if conferencia.papel == "aluno" else \
                conferencia.telefone_pendente[:100]
        if conferencia.email_pendente:
            if conferencia.papel == "aluno" and \
                    AlunoEspelho.objects.using(uso).filter(
                        email=conferencia.email_pendente).exclude(
                            cod_aluno=conferencia.cod_registro
                            ).exists():
                raise ErroOnboarding(
                    "E-mail pendente ja existe em outro aluno.")
            reg.email = conferencia.email_pendente
        try:
            with transaction.atomic(using=uso):
                if conferencia.papel == "instrutor" and not \
                        leituras_orm.coluna_sobrenome_instrutor_existe():
                    # save() completo pediria a coluna pre-0010.
                    campos = [c.name for c in reg._meta.fields
                              if c.name not in (
                                  "cod_instrutor", "sobrenome")]
                    reg.save(using=uso, update_fields=campos)
                else:
                    reg.save(using=uso)
        except IntegrityError as exc:
            raise ErroOnboarding(
                "E-mail ou CPF pendente ja existe em outro "
                "aluno. Nada foi validado.") from exc
        conferencia.documento_pendente = ""
        conferencia.telefone_pendente = ""
        conferencia.email_pendente = ""
        conferencia.campos_pendentes = campos_faltantes(
            conferencia.papel, reg)
        conferencia.estado = ConferenciaCadastro.Estado.VALIDADO
        conferencia.validado_por = ator
        conferencia.validado_em = timezone.now()
        conferencia.save(using=uso)
        _auditar(academia, ator, "cadastro_validado", conferencia,
                 {"papel": conferencia.papel,
                  "cod_registro": conferencia.cod_registro})
    return conferencia


def validar_lote_admin(academia, ator):
    """Valida em lote os completos com OK e sem divergencia."""
    uso = alias()
    ids = list(ConferenciaCadastro.objects.using(uso).filter(
        academia=academia,
        estado__in=[ConferenciaCadastro.Estado.OK_INSTRUTOR],
        divergencia="").values_list("pk", flat=True))
    ids += list(ConferenciaCadastro.objects.using(uso).filter(
        academia=academia, papel="instrutor",
        estado=ConferenciaCadastro.Estado.COMPLETADO,
        divergencia="").values_list("pk", flat=True))
    validados, recusados = 0, []
    for conferencia_id in ids:
        try:
            validar_admin(academia, conferencia_id, ator)
            validados += 1
        except ErroOnboarding as erro:
            recusados.append(str(erro))
    return validados, recusados


def resolver_ou_devolver(academia, conferencia_id, acao, ator):
    uso = alias()
    with transaction.atomic(using=uso):
        conferencia = ConferenciaCadastro.objects.using(
            uso).select_for_update().filter(
                pk=conferencia_id, academia=academia).first()
        if conferencia is None:
            raise ErroOnboarding("Conferencia fora da academia.")
        if conferencia.estado != \
                ConferenciaCadastro.Estado.SINALIZADO:
            raise ErroOnboarding(
                "So divergencia sinalizada resolve ou devolve. "
                "Confira o estado atual na fila.")
        if acao == "resolver":
            # Resolvida pelo admin: volta para o instrutor dar
            # o OK.
            conferencia.estado = \
                ConferenciaCadastro.Estado.COMPLETADO
            conferencia.divergencia = ""
        elif acao == "devolver":
            conferencia.estado = \
                ConferenciaCadastro.Estado.PENDENTE
        else:
            raise ErroOnboarding("Acao desconhecida.")
        conferencia.save(using=uso)
        _auditar(academia, ator, f"cadastro_{acao}", conferencia,
                 {})
    return conferencia


def contar_estados_conferencia(estados):
    """Pendencias acionaveis pelo instrutor na fila.

    Pendente aguarda o aluno completar (instrutor pode avisar),
    completado aguarda o OK dele e sinalizado tem divergencia.
    OK do instrutor ja aguarda o admin, fora desta conta.
    """
    contagem = {"pendente": 0, "aguardando_ok": 0,
                "divergencia": 0}
    for estado in estados or []:
        if estado == ConferenciaCadastro.Estado.PENDENTE:
            contagem["pendente"] += 1
        elif estado == ConferenciaCadastro.Estado.COMPLETADO:
            contagem["aguardando_ok"] += 1
        elif estado == ConferenciaCadastro.Estado.SINALIZADO:
            contagem["divergencia"] += 1
    contagem["total"] = sum(contagem.values())
    return contagem


def resumo_conferencia_instrutor(academia_id, cod_alunos):
    """KPI da fila so dos alunos atuais deste instrutor."""
    vazio = {**contar_estados_conferencia([]),
             "disponivel": False,
             "tendencia_7d": {"pendente": 0, "aguardando_ok": 0,
                              "divergencia": 0}}
    if not academia_id or not disponivel():
        return vazio
    try:
        linhas = list(ConferenciaCadastro.objects.using(alias()).filter(
            academia_id=academia_id, papel="aluno",
            cod_registro__in=list(cod_alunos or []),
        ).values_list("estado", "criado_em"))
        resumo = {**contar_estados_conferencia(
            [estado for estado, _ in linhas]), "disponivel": True}
        # Tendencia: entradas na fila nos ultimos 7 dias menos
        # as da semana anterior, por estado atual acionavel.
        agora = timezone.now()
        mapa = {
            ConferenciaCadastro.Estado.PENDENTE: "pendente",
            ConferenciaCadastro.Estado.COMPLETADO: "aguardando_ok",
            ConferenciaCadastro.Estado.SINALIZADO: "divergencia",
        }
        tendencia = {chave: 0 for chave in mapa.values()}
        for estado, criado_em in linhas:
            chave = mapa.get(estado)
            if not chave or criado_em is None:
                continue
            if criado_em >= agora - timedelta(days=7):
                tendencia[chave] += 1
            elif criado_em >= agora - timedelta(days=14):
                tendencia[chave] -= 1
        resumo["tendencia_7d"] = tendencia
        return resumo
    except DatabaseError:
        return vazio


def fila(academia, cod_instrutor=None):
    """Conferencias da academia com nome do registro."""
    if not disponivel():
        return []
    uso = alias()
    conferencias = list(ConferenciaCadastro.objects.using(uso)
                        .filter(academia=academia)
                        .exclude(estado=ConferenciaCadastro
                                 .Estado.VALIDADO)
                        .order_by("estado", "papel",
                                  "cod_registro"))
    resultado = []
    for conferencia in conferencias:
        reg = registro(conferencia.papel, conferencia.cod_registro)
        if reg is None:
            continue
        if cod_instrutor is not None:
            if conferencia.papel != "aluno" or \
                    reg.cod_instrutor_id != cod_instrutor:
                continue
        resultado.append({
            "conferencia": conferencia,
            "nome": " ".join(filter(None, [
                reg.nome, getattr(reg, "sobrenome", "") or ""])),
            "registro": reg,
        })
    return resultado
