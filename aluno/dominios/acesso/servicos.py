"""Controle de acesso/catraca: decisao unica do servidor.

A catraca (moderna, antiga com rele ou o sistema que a academia
ja usa) identifica a pessoa; quem decide liberar ou bloquear e
o WayGym, com a mesma fonte das telas: aluno ativo, mensalidade
vencida alem da carencia, aula experimental de hoje e
anti-passback. O conector na recepcao so traduz o protocolo do
equipamento e aplica a politica offline configurada quando a
internet cai. Sem a migration 0025 nada finge liberacao: a tela
avisa que aguarda o ritual e a API do conector recusa.
"""

import hashlib
import hmac
import secrets

from django.conf import settings
from django.db import DatabaseError
from django.utils import timezone

from ..core.servicos import ErroDominio

MODOS = (
    ("rede", "Catraca moderna (rede/IP)",
     "A catraca tem rede e leitor (facial, digital, cartão ou "
     "QR). O conector na recepção conversa com ela pelo IP e "
     "pergunta ao WayGym a cada passagem."),
    ("rele", "Catraca antiga (relé na botoeira)",
     "A catraca simples só destrava por pulso elétrico. Um relé "
     "de rede ou USB ligado na botoeira libera o giro quando o "
     "WayGym autoriza; a identificação vem do leitor ou do QR."),
    ("sincronizacao", "Sincronizar com o sistema atual",
     "A academia mantém o sistema de acesso que já usa. O "
     "WayGym entrega a lista de quem pode entrar (e até quando) "
     "e recebe as passagens de volta."),
    ("recepcao_qr", "Recepção com QR do app",
     "Sem catraca: o aluno mostra o QR do app na recepção e a "
     "tela confirma na hora se pode entrar."),
)

STATUS_ATIVO = {"ativo", "ativa", "true", "t", "1", "sim", "s"}


def _alias():
    return "erp" if "erp" in settings.DATABASES else "default"


def _modelos():
    from ...models_plataforma import AcessoAcademia, RegistroAcesso
    return AcessoAcademia, RegistroAcesso


def configuracao(academia_id):
    """Config salva ou None (sem linha ou pre-0025)."""
    AcessoAcademia, _ = _modelos()
    try:
        return (AcessoAcademia.objects.using(_alias())
                .filter(academia_id=academia_id).first())
    except DatabaseError:
        return None


def aguardando_0025(academia_id):
    AcessoAcademia, _ = _modelos()
    try:
        AcessoAcademia.objects.using(_alias()).filter(
            academia_id=academia_id).exists()
    except DatabaseError:
        return True
    return False


def resumo_para_admin(academia_id, base=""):
    config = configuracao(academia_id)
    _, RegistroAcesso = _modelos()
    ultimos = []
    if config is not None:
        try:
            ultimos = list(
                RegistroAcesso.objects.using(_alias())
                .filter(academia_id=academia_id)[:20])
        except DatabaseError:
            ultimos = []
    return {
        "aguarda_0025": aguardando_0025(academia_id),
        "ativo": bool(config and config.ativo),
        "modo": config.modo if config else "rede",
        "modos": [
            {"nome": nome, "rotulo": rotulo, "descricao": descricao,
             "atual": (config.modo if config else "rede") == nome}
            for nome, rotulo, descricao in MODOS],
        "catraca_host": config.catraca_host if config else "",
        "catraca_porta": config.catraca_porta if config else "",
        "rele_pulso_ms": config.rele_pulso_ms if config else 500,
        "rele_canal": config.rele_canal if config else 1,
        "sincronizacao_url": (
            config.sincronizacao_url if config else ""),
        "bloquear_inadimplente": (
            config.bloquear_inadimplente if config else True),
        "carencia_dias": config.carencia_dias if config else 5,
        "permitir_experimental": (
            config.permitir_experimental if config else True),
        "anti_passback": config.anti_passback if config else False,
        "offline": config.offline if config else "ultima_lista",
        "conector_configurado": bool(
            config and config.conector_configurado),
        "conector_visto_em": (
            config.conector_visto_em if config else None),
        "url_conector": f"{base}/api/acesso/v1/" if base else "",
        "ultimos_acessos": ultimos,
    }


def salvar_configuracao(academia, dados, ator=None):
    """Salva a tela Acesso; devolve a chave nova ou ''.

    A chave do conector so nasce/troca quando o admin pede
    (gerar_chave): o valor cru volta uma unica vez para a tela
    mostrar e colar no conector; no banco fica so o hash.
    """
    AcessoAcademia, _ = _modelos()
    modo = str(dados.get("modo") or "rede")
    if modo not in {nome for nome, _r, _d in MODOS}:
        raise ErroDominio("Modo de acesso inválido.")
    try:
        carencia = int(dados.get("carencia_dias") or 0)
        pulso = int(dados.get("rele_pulso_ms") or 500)
        canal = int(dados.get("rele_canal") or 1)
        porta_bruta = str(dados.get("catraca_porta") or "").strip()
        porta = int(porta_bruta) if porta_bruta else None
    except (TypeError, ValueError):
        raise ErroDominio(
            "Confira os números: carência, pulso, canal e porta "
            "precisam ser números inteiros.")
    if not 0 <= carencia <= 90:
        raise ErroDominio("A carência vai de 0 a 90 dias.")
    if not 100 <= pulso <= 10000:
        raise ErroDominio("O pulso do relé vai de 100 a 10000 ms.")
    if porta is not None and not 1 <= porta <= 65535:
        raise ErroDominio("A porta da catraca vai de 1 a 65535.")
    offline = str(dados.get("offline") or "ultima_lista")
    if offline not in {"ultima_lista", "liberar", "bloquear"}:
        raise ErroDominio("Política offline inválida.")
    try:
        config, _criada = AcessoAcademia.objects.using(
            _alias()).get_or_create(academia=academia)
    except DatabaseError:
        raise ErroDominio(
            "O controle de acesso aguarda a migration 0025 ser "
            "aplicada pelo ritual. Nada foi salvo.")
    config.ativo = bool(dados.get("ativo"))
    config.modo = modo
    # O modo manda nos campos, sem apagar os escondidos: trocar
    # de modo e voltar nao perde o que ja estava configurado.
    if "catraca_host" in dados:
        config.catraca_host = str(dados["catraca_host"] or "")[:120]
    if "catraca_porta" in dados:
        config.catraca_porta = porta
    config.rele_pulso_ms = pulso
    config.rele_canal = canal
    if "sincronizacao_url" in dados:
        config.sincronizacao_url = str(
            dados["sincronizacao_url"] or "")[:200]
    config.bloquear_inadimplente = bool(
        dados.get("bloquear_inadimplente"))
    config.carencia_dias = carencia
    config.permitir_experimental = bool(
        dados.get("permitir_experimental"))
    config.anti_passback = bool(dados.get("anti_passback"))
    config.offline = offline
    config.atualizado_por = ator
    chave_nova = ""
    if dados.get("gerar_chave") or not config.chave_conector_hash:
        chave_nova = "wg_" + secrets.token_urlsafe(32)
        config.chave_conector_hash = hashlib.sha256(
            chave_nova.encode("utf-8")).hexdigest()
    config.save(using=_alias())
    return chave_nova


def academia_da_chave(chave):
    """Academia dona da chave do conector, ou None.

    A chave e o unico segredo do conector: comparada por hash,
    nunca guardada crua, e vale so para a academia dela.
    """
    if not chave:
        return None
    AcessoAcademia, _ = _modelos()
    resumo = hashlib.sha256(
        str(chave).encode("utf-8")).hexdigest()
    try:
        config = (AcessoAcademia.objects.using(_alias())
                  .select_related("academia")
                  .filter(chave_conector_hash=resumo).first())
    except DatabaseError:
        return None
    if config is None or not hmac.compare_digest(
            config.chave_conector_hash, resumo):
        return None
    config.conector_visto_em = timezone.now()
    config.save(using=_alias(), update_fields=["conector_visto_em"])
    return config


def _nome(pessoa):
    return " ".join(
        parte for parte in (
            getattr(pessoa, "nome", ""),
            getattr(pessoa, "sobrenome", "") or "") if parte).strip()


def _identificar(academia_id, identificador):
    """Pessoa por codigo, documento/CPF ou e-mail da academia.

    Devolve (papel, codigo, nome, registro) ou None. So gente
    da propria academia: identificador de outra nao existe aqui.
    """
    from ...models_espelho import (
        AlunoEspelho, AulaExperimentalEspelho, InstrutorEspelho)

    texto = str(identificador or "").strip()
    if not texto:
        return None
    digitos = "".join(c for c in texto if c.isdigit())
    alunos = AlunoEspelho.objects.using(_alias()).filter(
        academia_id=academia_id)
    aluno = None
    if digitos and len(digitos) <= 10:
        aluno = alunos.filter(cod_aluno=int(digitos)).first()
    if aluno is None and digitos:
        aluno = alunos.filter(documento=digitos).first()
    if aluno is None and "@" in texto:
        aluno = alunos.filter(email__iexact=texto).first()
    if aluno is not None:
        return "aluno", aluno.cod_aluno, _nome(aluno), aluno
    instrutores = InstrutorEspelho.objects.using(_alias()).filter(
        academia_id=academia_id)
    instrutor = None
    if digitos and len(digitos) <= 10:
        instrutor = instrutores.filter(
            cod_instrutor=int(digitos)).first()
    if instrutor is None and "@" in texto:
        instrutor = instrutores.filter(email__iexact=texto).first()
    if instrutor is not None:
        return ("instrutor", instrutor.cod_instrutor,
                _nome(instrutor), instrutor)
    if "@" in texto:
        aula = (AulaExperimentalEspelho.objects.using(_alias())
                .filter(academia_id=academia_id,
                        email__iexact=texto,
                        data_aula=timezone.localdate())
                .exclude(status__in=["cancelada", "faltou"])
                .order_by("hora_aula").first())
        if aula is not None:
            return "experimental", aula.pk, aula.nome, aula
    return None


def _mensalidade_vencida(academia_id, cod_aluno, hoje):
    """Cobranca pendente vencida mais antiga do aluno, ou None."""
    from ...models_plataforma import CobrancaAluno
    try:
        return (CobrancaAluno.objects.using(_alias())
                .filter(academia_id=academia_id,
                        cod_aluno=cod_aluno, status="pendente",
                        vencimento__lt=hoje)
                .order_by("vencimento").first())
    except DatabaseError:
        return None


def decidir(config, identificador, direcao="entrada",
            metodo="", origem="conector", registrar=True):
    """Decide a passagem e registra a tentativa.

    Saida sempre libera quem foi identificado (ninguem fica
    preso dentro); entrada segue as regras da tela Acesso.
    """
    academia_id = config.academia_id
    hoje = timezone.localdate()
    direcao = direcao if direcao in {"entrada", "saida"} else "entrada"
    pessoa = _identificar(academia_id, identificador)
    if pessoa is None:
        resultado = {
            "liberado": False, "papel": "", "codigo": None,
            "nome": "",
            "motivo": "Credencial não reconhecida nesta academia.",
        }
    else:
        papel, codigo, nome, registro = pessoa
        liberado, motivo = True, "Acesso liberado."
        if not config.ativo:
            liberado, motivo = False, (
                "Controle de acesso desligado nesta academia.")
        elif direcao == "saida":
            motivo = "Saída liberada."
        elif papel == "aluno":
            status = str(getattr(registro, "status", "") or "")
            if status.strip().lower() not in STATUS_ATIVO:
                liberado, motivo = False, (
                    "Cadastro inativo. Procure a recepção.")
            elif config.bloquear_inadimplente:
                vencida = _mensalidade_vencida(
                    academia_id, codigo, hoje)
                if vencida is not None:
                    dias = (hoje - vencida.vencimento).days
                    if dias > config.carencia_dias:
                        liberado, motivo = False, (
                            f"Mensalidade vencida há {dias} dia(s), "
                            f"além da carência de "
                            f"{config.carencia_dias} dia(s). "
                            "Procure a recepção.")
                    else:
                        motivo = (
                            "Acesso liberado. Mensalidade vencida "
                            f"há {dias} dia(s), dentro da carência.")
        elif papel == "experimental":
            if not config.permitir_experimental:
                liberado, motivo = False, (
                    "Aula experimental não libera a catraca "
                    "nesta academia.")
            else:
                motivo = "Aula experimental de hoje. Bom treino!"
        elif papel == "instrutor":
            if getattr(registro, "status", None) is False:
                liberado, motivo = False, (
                    "Cadastro de instrutor inativo.")
        if liberado and direcao == "entrada" and config.anti_passback:
            _, RegistroAcesso = _modelos()
            ultimo = (RegistroAcesso.objects.using(_alias())
                      .filter(academia_id=academia_id, papel=papel,
                              codigo=codigo, liberado=True)
                      .order_by("-criado_em", "-id").first())
            if ultimo is not None and ultimo.direcao == "entrada":
                liberado, motivo = False, (
                    "Anti-passback: a última passagem foi uma "
                    "entrada sem saída registrada.")
        resultado = {
            "liberado": liberado, "papel": papel,
            "codigo": codigo, "nome": nome, "motivo": motivo,
        }
    resultado["direcao"] = direcao
    if registrar:
        _, RegistroAcesso = _modelos()
        try:
            RegistroAcesso.objects.using(_alias()).create(
                academia_id=academia_id, papel=resultado["papel"],
                codigo=resultado["codigo"], nome=resultado["nome"],
                identificador=str(identificador or "")[:80],
                metodo=str(metodo or "")[:30], direcao=direcao,
                liberado=resultado["liberado"],
                motivo=resultado["motivo"][:200], origem=origem)
        except DatabaseError:
            pass
    return resultado


def lista_autorizados(config):
    """Lista para sincronizar/offline: quem pode entrar e ate quando.

    Mesma regra da decisao online, sem anti-passback (ele depende
    da ultima passagem, que so o servidor/conector conhece).
    """
    from ...models_espelho import AlunoEspelho, InstrutorEspelho

    academia_id = config.academia_id
    hoje = timezone.localdate()
    pessoas = []
    alunos = (AlunoEspelho.objects.using(_alias())
              .filter(academia_id=academia_id).order_by("nome"))
    for aluno in alunos:
        status = str(aluno.status or "").strip().lower()
        if status not in STATUS_ATIVO:
            continue
        valido_ate = None
        if config.bloquear_inadimplente:
            vencida = _mensalidade_vencida(
                academia_id, aluno.cod_aluno, hoje)
            if vencida is not None:
                from datetime import timedelta
                valido_ate = vencida.vencimento + timedelta(
                    days=config.carencia_dias)
                if valido_ate < hoje:
                    continue
        pessoas.append({
            "papel": "aluno", "codigo": aluno.cod_aluno,
            "nome": _nome(aluno),
            "identificadores": [
                str(aluno.cod_aluno),
                "".join(c for c in (aluno.documento or "")
                        if c.isdigit()),
                aluno.email or ""],
            "valido_ate": (
                valido_ate.isoformat() if valido_ate else None),
        })
    instrutores = (InstrutorEspelho.objects.using(_alias())
                   .filter(academia_id=academia_id)
                   .exclude(status=False).order_by("nome"))
    for instrutor in instrutores:
        pessoas.append({
            "papel": "instrutor", "codigo": instrutor.cod_instrutor,
            "nome": _nome(instrutor),
            "identificadores": [
                str(instrutor.cod_instrutor),
                instrutor.email or ""],
            "valido_ate": None,
        })
    return {
        "academia_id": academia_id,
        "gerado_em": timezone.now().isoformat(),
        "offline": config.offline,
        "pessoas": pessoas,
    }
