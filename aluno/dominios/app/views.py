"""API /api/app/v1/ do aplicativo WayGym (aluno, instrutor e admin).

Mesmas regras do web, sem sessao de navegador: login reaproveita
contas.servicos.autenticar (rate limit, mensagem unica, dono
separado, academia operante), dados vem dos mesmos servicos das
telas (dados_perfil, treinos, notificacoes, gerar_pix) e o
escopo de tenant nasce do token, nunca do corpo do pedido.
Aluno so ve o dele: nenhum endpoint recebe cod_aluno de fora.
"""

import base64
import hashlib
import io
import json
import logging
import re
import threading
import time
import urllib.request
import uuid
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from ..academia import onboarding, servicos_importacao
from ..academia import servicos as academia_servicos
from ..academia import servicos_telas
from ..contas import servicos as contas_servicos
from ..contas.autenticacao import ip_cliente
from ..core import base, imagens, lgpd, push, servicos_notificacoes, tenant
from ..core.base import formatar_brl, limpar_none, status_bool
from ..core.servicos import ContextoOperacao, ErroDominio
from ..pagamentos import gateway as gateway_mod
from ..pagamentos import servicos as pagamentos_servicos
from ..pagamentos import servicos_metodos as metodos_servicos
from ..treinos import servicos as treinos_servicos
from . import tokens

logger = logging.getLogger(__name__)

LIMITE_CORPO = 16 * 1024
# Teto por usuario/IP na API autenticada: app legitimo fica bem
# abaixo; abuso vira 429 sem derrubar o resto do sistema.
LIMITE_PEDIDOS_MINUTO = 300


def _resposta(dados, status=200):
    resposta = JsonResponse(dados, status=status)
    resposta["Cache-Control"] = "no-store"
    return resposta


def _erro_transitorio():
    # Banco/conexao indisponivel agora NAO e sessao expirada:
    # 503 com codigo proprio para o app manter os tokens e
    # tentar de novo, sem deslogar o aluno.
    return _erro(
        "Servidor temporariamente indisponível. "
        "Tente de novo em alguns instantes.",
        status=503, codigo="temporario")


def _erro(mensagem, status=400, codigo=None):
    dados = {"erro": mensagem}
    if codigo:
        dados["codigo"] = codigo
    return _resposta(dados, status=status)


def _corpo(request):
    if len(request.body or b"") > LIMITE_CORPO:
        raise ValueError("corpo grande demais")
    if not request.body:
        return {}
    dados = json.loads(request.body.decode("utf-8"))
    if not isinstance(dados, dict):
        raise ValueError("corpo nao e objeto")
    return dados


def _metodo(request, esperado):
    if request.method != esperado:
        return _erro("Método não permitido.", status=405)
    return None


def _rate_limit(chave):
    janela = int(__import__("time").time() // 60)
    chave_cache = f"app-rate:{chave}:{janela}"
    try:
        atual = cache.get(chave_cache) or 0
        if atual >= LIMITE_PEDIDOS_MINUTO:
            return False
        cache.set(chave_cache, atual + 1, timeout=70)
    except Exception:
        # Cache fora do ar nao fecha o app; o login continua com
        # a trava propria de forca bruta.
        return True
    return True


def _academia(academia_id):
    if not academia_id:
        return None
    from ...models_plataforma import Academia
    from ..contas import convites
    try:
        return (Academia.objects.using(convites.alias())
                .filter(pk=academia_id).first())
    except DatabaseError:
        return None


def _autenticar(request):
    """Claims do Bearer ou None; familia revogada nao passa."""
    cabecalho = request.headers.get("Authorization", "")
    if not cabecalho.startswith("Bearer "):
        return None
    claims = tokens.ler_acesso(cabecalho[7:].strip())
    if claims is None:
        return None
    if not _rate_limit(f"u{claims.get('sub')}"):
        return "rate"
    return claims


def _contexto(claims, request):
    academia = _academia(claims.get("academia_id"))
    nome = claims.get("nome") or "Aluno"
    contexto = ContextoOperacao(
        academia=academia,
        ator=("aluno", claims["cod_aluno"], nome),
        usuario_id=claims["sub"],
        username="",
        tenant_vinculado=bool(claims.get("academia_id")),
        base_url=request.build_absolute_uri("/").rstrip("/"),
    )
    # Notificacao com o ator certo, mesma matriz do web.
    contexto.notificar = lambda *a, **k: servicos_notificacoes.gravar(
        contexto, base.supabase, *a, **k)
    return contexto


def _contexto_instrutor(claims, request):
    academia = _academia(claims.get("academia_id"))
    nome = claims.get("nome") or "Instrutor"
    contexto = ContextoOperacao(
        academia=academia,
        ator=("instrutor", claims["cod_instrutor"], nome),
        usuario_id=claims["sub"],
        username="",
        tenant_vinculado=bool(claims.get("academia_id")),
        base_url=request.build_absolute_uri("/").rstrip("/"),
    )
    contexto.notificar = lambda *a, **k: servicos_notificacoes.gravar(
        contexto, base.supabase, *a, **k)
    # Modulos da academia para servicos que exigem flag
    # (agenda experimental); sem academia vinculada, legado.
    if academia is not None:
        contexto.modulos = {
            modulo: academia.modulo_ativo(modulo)
            for modulo in ("aulas_experimentais", "notificacoes")
        }
    return contexto


def _contexto_admin(claims, request):
    academia = _academia(claims.get("academia_id"))
    nome = claims.get("nome") or "Administração"
    contexto = ContextoOperacao(
        academia=academia,
        ator=("admin", None, nome),
        usuario_id=claims["sub"],
        username="",
        tenant_vinculado=bool(claims.get("academia_id")),
        base_url=request.build_absolute_uri("/").rstrip("/"),
    )
    contexto.notificar = lambda *a, **k: servicos_notificacoes.gravar(
        contexto, base.supabase, *a, **k)
    if academia is not None:
        contexto.modulos = {
            modulo: academia.modulo_ativo(modulo)
            for modulo in ("aulas_experimentais", "notificacoes")
        }
    return contexto


def _vinculo_admin_valido(claims):
    """Admin vinculado: vinculo ativo da academia do token.

    Sem academia no token e o admin legado (superusuario), sem
    vinculo para conferir. Com academia, vinculo revogado ou de
    outra academia fecha a sessao do app na hora, sem esperar o
    refresh expirar. Erro de leitura fecha (fail-closed): dado
    de gestao nao abre no escuro.
    """
    academia_id = claims.get("academia_id")
    if not academia_id:
        return True
    from ...models_plataforma import VinculoAcademia
    from ..contas import convites
    try:
        vinculo = VinculoAcademia.ativo_do_usuario(
            claims.get("sub"), papel="admin",
            using=convites.alias())
    except Exception:
        logger.exception("Vinculo do admin ilegivel no app")
        return False
    return bool(vinculo and vinculo.academia_id == academia_id)


def _com_papel(view, papel):
    """Autentica, confere o papel do token e revalida o registro.

    Token de aluno nao abre rota de instrutor e vice-versa:
    papel vem do token assinado, nunca do corpo do pedido.
    Registro inativado ou academia suspensa revoga/fecha.
    """
    def embrulho(request, *args, **kwargs):
        try:
            claims = _autenticar(request)
        except tokens.ErroTransitorio:
            return _erro_transitorio()
        if claims == "rate":
            return _erro(
                "Muitas requisições. Aguarde um minuto.",
                status=429, codigo="rate_limit")
        if claims is None:
            return _erro(
                "Sessão expirada. Entre novamente.",
                status=401, codigo="sessao_expirada")
        # Token antigo (antes do app do instrutor) nao tinha
        # papel: era sempre aluno.
        if (claims.get("papel") or "aluno") != papel:
            return _erro(
                "Este acesso não é desta área do aplicativo.",
                status=403, codigo="papel_sem_app")
        codigo = claims.get(
            "cod_aluno" if papel == "aluno" else "cod_instrutor")
        if papel != "admin" and not codigo:
            return _erro(
                "Sessão expirada. Entre novamente.",
                status=401, codigo="sessao_expirada")
        with tenant.escopo(claims.get("academia_id")):
            if papel == "admin" and not _vinculo_admin_valido(claims):
                tokens.revogar_familia(claims.get("familia"))
                return _erro(
                    "Sessão expirada. Entre novamente.",
                    status=401, codigo="sessao_expirada")
            linha = (base._linha(papel, f"cod_{papel}", codigo)
                     if papel != "admin" else {})
            if linha and status_bool(linha.get("status")) is False:
                tokens.revogar_familia(claims.get("familia"))
                return _erro(
                    "Sessão expirada. Entre novamente.",
                    status=401, codigo="sessao_expirada")
            academia = _academia(claims.get("academia_id"))
            if claims.get("academia_id") and (
                    academia is None or not academia.operante):
                return _erro(
                    "A academia está indisponível no momento.",
                    status=403, codigo="academia_indisponivel")
            try:
                return view(request, claims, *args, **kwargs)
            except tokens.ErroTransitorio:
                return _erro_transitorio()
            except ErroDominio as erro:
                return _erro(
                    erro.mensagem or "Não foi possível concluir.",
                    status=erro.status if erro.status >= 400 else 400)
            except Exception:
                logger.exception("Erro na API do app")
                return _erro(
                    "Não foi possível concluir agora. "
                    "Tente de novo em alguns minutos.", status=500)
    return csrf_exempt(embrulho)


def _com_aluno(view):
    return _com_papel(view, "aluno")


def _com_instrutor(view):
    return _com_papel(view, "instrutor")


def _com_admin(view):
    return _com_papel(view, "admin")


def _serializar(valor):
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, dict):
        return {k: _serializar(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_serializar(v) for v in valor]
    if hasattr(valor, "__dict__"):
        return _serializar(vars(valor))
    return valor


def _rotulo_validade(valor):
    if isinstance(valor, dict):
        return valor.get("rotulo") or ""
    return valor or ""


def _treino_json(treino):
    if not treino:
        return None
    return _serializar({
        "cod_treino": treino.get("cod_treino"),
        "tipo_treino": treino.get("tipo_treino") or "",
        "objetivo": limpar_none(treino.get("objetivo")),
        "observacoes": limpar_none(treino.get("observacoes")),
        "data_inicio": treino.get("data_inicio"),
        "data_final": treino.get("data_final"),
        "validade_status": _rotulo_validade(treino.get("validade_status")),
        "conclusao": bool(treino.get("conclusao")),
        "exercicios": [{
            "cod_exercicio": ex.get("cod_exercicio"),
            "nome_exercicio": ex.get("nome_exercicio") or "",
            "serie": ex.get("serie"),
            "repeticoes": ex.get("repeticoes"),
            "carga": ex.get("carga"),
            "intervalo": limpar_none(ex.get("intervalo")),
            "observacao": limpar_none(ex.get("observacao")),
            "concluido": bool(ex.get("concluido")),
            "gif_url": ex.get("gif_url") or "",
            "gif_instrucao": ex.get("gif_instrucao") or "",
        } for ex in treino.get("exercicios") or []],
    })


def _avaliacao_json(avaliacao):
    if avaliacao is None:
        return None
    dados = vars(avaliacao) if hasattr(avaliacao, "__dict__") \
        else dict(avaliacao)
    return _serializar({
        "id": dados.get("id"),
        "data_avaliacao": dados.get("data_avaliacao"),
        "peso": dados.get("peso"),
        "altura": dados.get("altura"),
        "imc": dados.get("imc"),
        "meta": dados.get("meta"),
        "observacoes": limpar_none(dados.get("observacoes")),
        "validade_ate": dados.get("validade_ate"),
        "validade_status": _rotulo_validade(dados.get("validade_status")),
    })


def _pagamento_json(pagamento):
    if not pagamento:
        return None
    return _serializar({
        "status": pagamento.get("status") or "",
        "valor": pagamento.get("valor"),
        "valor_fmt": pagamento.get("valor_fmt")
        or formatar_brl(pagamento.get("valor")),
        "criado_em": pagamento.get("criado_em"),
        "mp_payment_id": str(pagamento.get("mp_payment_id") or ""),
        # Banco direto/outros gateways: sem mp_payment_id, quem
        # identifica o Pix pendente e a cobranca do aluno.
        "cobranca_id": pagamento.get("cobranca_id"),
        "vencimento": pagamento.get("vencimento"),
        "metodo": pagamento.get("metodo") or "",
        "qr_code": pagamento.get("qr_code") or "",
        "qr_code_base64": pagamento.get("qr_code_base64") or "",
        "expira_em": pagamento.get("expira_em"),
    })


def _metodos_pagamento(claims):
    """Metodos ativos da academia para as abas Pix/Cartao/Boleto.

    Fail-soft: gateway ilegivel nao quebra o payload de
    pagamentos; o app mostra Pix (legado) e esconde o resto
    atras de mensagem honesta, sem botao falso.
    """
    padrao = {"pix_manual": True, "cartao_recorrente": False,
              "cartao_parcelado": False, "boleto_hibrido": False}
    academia_id = (claims or {}).get("academia_id")
    if not academia_id:
        return padrao
    try:
        from ..pagamentos.adaptadores import SUPORTE
        suporte = SUPORTE.get(
            gateway_mod.gateway_da_academia(academia_id), set())
        return {
            metodo: bool(
                metodo in suporte
                and gateway_mod.metodo_ativo(academia_id, metodo))
            for metodo in padrao
        }
    except Exception:
        logger.exception("Metodos de pagamento ilegíveis no app")
        return padrao


def _cartao_config_json(claims):
    """Gateway + chave publica para tokenizar no aparelho.

    Public Key e publica por desenho (a mesma da tela web);
    access token/segredo nunca saem daqui. Nos gateways sem
    tokenizacao propria o app abre o checkout hospedado do
    provedor: numero de cartao nunca passa pelo WayGym.
    """
    padrao = {"gateway": "mercadopago", "rotulo": "Mercado Pago",
              "public_key": "", "ambiente": gateway_mod.ambiente_gateway()}
    academia_id = (claims or {}).get("academia_id")
    if not academia_id:
        return padrao
    try:
        from ..pagamentos.adaptadores import ROTULOS
        config = gateway_mod._config(academia_id)
        gateway = config.gateway if config else "mercadopago"
        return {
            "gateway": gateway,
            "rotulo": ROTULOS.get(gateway, gateway),
            "public_key": (config.public_key or "")
            if config and gateway == "mercadopago" else "",
            "ambiente": gateway_mod.ambiente_gateway(),
        }
    except Exception:
        logger.exception("Config de cartao ilegivel no app")
        return padrao


def _historico_metodos(claims):
    """Assinaturas/cobrancas do aluno via servicos_metodos.

    Fail-soft total: pre-0020/erro de leitura devolve vazio e
    o payload atual (plano/historico MP/pix pendente) segue.
    """
    if not claims or not claims.get("academia_id"):
        return {"assinaturas": [], "cobrancas": []}
    try:
        return metodos_servicos.historico_aluno(
            claims["academia_id"], claims["cod_aluno"]) or {}
    except Exception:
        logger.exception("Historico de metodos ilegivel no app")
        return {"assinaturas": [], "cobrancas": []}


def _cartao_salvo_json(historico):
    for assinatura in historico.get("assinaturas") or []:
        if getattr(assinatura, "metodo", "") != "cartao_recorrente":
            continue
        if getattr(assinatura, "status", "") == "cancelada":
            continue
        return _serializar({
            "assinatura_id": assinatura.pk,
            # Pre-0021 a mascara pode nao existir: vazio honesto,
            # nunca final inventado.
            "bandeira": getattr(assinatura, "cartao_bandeira", "") or "",
            "final": getattr(assinatura, "cartao_final", "") or "",
            "status": assinatura.status,
            "proxima_cobranca": assinatura.proxima_cobranca,
            "dia_vencimento": assinatura.dia_vencimento,
            "valor": assinatura.valor,
            "valor_fmt": formatar_brl(assinatura.valor),
        })
    return None


def _boleto_pendente_json(historico):
    for cobranca in historico.get("cobrancas") or []:
        if getattr(cobranca, "metodo", "") != "boleto_hibrido":
            continue
        if getattr(cobranca, "status", "") != "pendente":
            continue
        return _serializar({
            "cobranca_id": cobranca.pk,
            "status": cobranca.status,
            "valor": cobranca.valor,
            "valor_fmt": formatar_brl(cobranca.valor),
            "vencimento": cobranca.vencimento,
            # codigo_barras guarda a linha digitavel do boleto.
            "codigo_barras": cobranca.codigo_barras or "",
            "boleto_url": cobranca.boleto_url or "",
            "qr_code": cobranca.qr_code or "",
            "qr_code_base64": cobranca.qr_code_base64 or "",
            "criado_em": cobranca.criado_em,
            "expira_em": (
                metodos_servicos.expira_em_cobranca(cobranca)
                if cobranca.status == "pendente" else None),
        })
    return None


def _cobranca_historico_json(cobranca):
    return _pagamento_json({
        "status": cobranca.status,
        "valor": cobranca.valor,
        "valor_fmt": formatar_brl(cobranca.valor),
        "criado_em": cobranca.criado_em,
        "mp_payment_id": "",
        "cobranca_id": cobranca.pk,
        "vencimento": cobranca.vencimento,
        "metodo": cobranca.metodo,
        "qr_code": cobranca.qr_code or "",
        "qr_code_base64": cobranca.qr_code_base64 or "",
    })


def _cobrancas_pix(claims):
    """Cobrancas Pix (banco direto/gateway) do proprio aluno.

    Sem elas o app nao enxergava o Pix pendente de banco
    direto ao reabrir (so o recem-gerado, sem id para
    cancelar) nem o historico dessas cobrancas.
    """
    if not claims or not claims.get("academia_id"):
        return []
    from ...models_plataforma import CobrancaAluno
    from ..contas import convites
    try:
        cobrancas = list(
            CobrancaAluno.objects.using(convites.alias()).filter(
                academia_id=claims["academia_id"],
                cod_aluno=claims["cod_aluno"],
                metodo="pix_manual")[:20])
    except DatabaseError:
        return []
    return [{
        "status": c.status,
        "valor": c.valor,
        "valor_fmt": formatar_brl(c.valor),
        "criado_em": c.criado_em,
        "mp_payment_id": "",
        "cobranca_id": c.pk,
        "vencimento": c.vencimento,
        "metodo": c.metodo,
        "qr_code": c.qr_code or "",
        "qr_code_base64": c.qr_code_base64 or "",
        "expira_em": (
            metodos_servicos.expira_em_cobranca(c)
            if c.status == "pendente" else None),
    } for c in cobrancas]


def _pix_pendente(tela, claims):
    pix = tela.get("pix_pendente")
    if pix:
        if not pix.get("expira_em") and pix.get("criado_em"):
            from ..pagamentos.servicos import _expira_pix
            pix = {**pix, "expira_em": _expira_pix(
                pix["criado_em"]).isoformat()}
        return _pagamento_json(pix)
    for cobranca in _cobrancas_pix(claims):
        if cobranca["status"] == "pendente":
            return _pagamento_json(cobranca)
    return None


def _plano_json(contexto_tela, claims=None):
    # Dia de vencimento do aluno (proprio ou padrao da
    # academia), resolvido no servidor: o app so mostra.
    from ..pagamentos.vencimento import (
        config_academia, dia_efetivo)
    aluno = contexto_tela.get("aluno") or {}
    return {
        "nome": limpar_none(contexto_tela.get("plano_nome")),
        "valor_mensalidade": _serializar(
            contexto_tela.get("valor_mensalidade")),
        "valor_fmt": contexto_tela.get("valor_mensalidade_fmt") or "",
        "dia_vencimento": dia_efetivo(
            aluno, config_academia(
                (claims or {}).get("academia_id")
                or aluno.get("academia_id"))),
    }


def _usuario_json(sessao):
    """Identidade do login/refresh, por papel (sem impersonacao)."""
    papel = sessao.get("papel") or "aluno"
    usuario = {
        "papel": papel,
        "cod_aluno": sessao.get("cod_aluno"),
        "cod_instrutor": sessao.get("cod_instrutor"),
        "nome": sessao.get("nome_exibicao") or "",
        "academia_nome": sessao.get("academia_nome") or "",
    }
    return {"papel": papel, "usuario": usuario,
            "aluno": usuario, "instrutor": usuario,
            "admin": usuario}


def _notas_atualizacao():
    """Notas da versao atual (app/atualizacao.json, a mesma
    fonte que o manifesto OTA carrega): o card de atualizacao
    mostra o que foi ajustado. Arquivo ausente/quebrado vira
    lista vazia, nunca erro na tela do app."""
    try:
        caminho = (Path(settings.BASE_DIR) / "app"
                   / "atualizacao.json")
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        notas = dados.get("notas") or []
        return [str(n)[:300] for n in notas if str(n).strip()][:8]
    except Exception:
        return []


@csrf_exempt
def versao(request):
    """Versao atual do app, publica: o app instalado compara
    com a dele e avisa quando ha atualizacao, com o link de
    download. Sem dado de conta, sem token."""
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    return _resposta({
        "versao_atual": getattr(
            settings, "WAYGYM_APP_VERSAO_ATUAL", "") or "",
        # Runtime da versao atual: mesmo runtime do aparelho =
        # atualizacao de tela/logica, que entra por dentro do
        # app (OTA) e nunca vira download de APK. Runtime
        # diferente = parte nativa nova, ai baixa o aplicativo.
        "runtime_atual": getattr(
            settings, "WAYGYM_APP_RUNTIME_ATUAL", "") or "",
        "notas": _notas_atualizacao(),
        "url_android": getattr(
            settings, "WAYGYM_APP_ANDROID_URL", "") or "",
        "url_ios": getattr(settings, "WAYGYM_APP_IOS_URL", "") or "",
    })


# Atualizacao dentro do app (OTA): protocolo expo-updates v1
# servido pelo proprio servidor, sem conta Expo/EAS. O
# workflow publica bundle/assets e o manifesto na release
# fixa "app-ota"; aqui o manifesto e conferido (plataforma e
# runtime compativeis) e entregue em multipart/mixed, que e o
# formato que o expo-updates espera. Sem manifesto publicado
# ou incompativel: 204, o app segue na versao que ja tem.
_OTA_CACHE = {}
_OTA_CACHE_SEGUNDOS = 300


def _buscar_manifesto_ota(plataforma):
    """Manifesto publicado da plataforma, com cache curto.
    Qualquer falha (sem release, rede, JSON quebrado) vira
    None: atualizar nunca pode derrubar o app."""
    agora = time.monotonic()
    guardado = _OTA_CACHE.get(plataforma)
    if guardado and agora - guardado[0] < _OTA_CACHE_SEGUNDOS:
        return guardado[1]
    manifesto = None
    base = getattr(settings, "WAYGYM_OTA_MANIFEST_BASE_URL", "") or ""
    if base:
        url = f"{base}/ota-manifest-{plataforma}.json"
        try:
            pedido = urllib.request.Request(
                url, headers={"User-Agent": "WayGym-OTA"})
            with urllib.request.urlopen(pedido, timeout=5) as resp:
                bruto = resp.read(1024 * 1024 + 1)
            if len(bruto) <= 1024 * 1024:
                dados = json.loads(bruto.decode("utf-8"))
                if (isinstance(dados, dict) and dados.get("id")
                        and dados.get("runtimeVersion")
                        and isinstance(dados.get("launchAsset"), dict)
                        and dados["launchAsset"].get("url")
                        and dados["launchAsset"].get("hash")):
                    manifesto = dados
        except Exception:
            manifesto = None
    _OTA_CACHE[plataforma] = (agora, manifesto)
    return manifesto


# Reserva do OTA a partir do APK publicado: o defeito da
# v1.0.25 -> v1.0.26 foi o manifesto nunca ter sido publicado
# (o workflow ativo no GitHub nao tinha o job OTA, que depende
# de copia manual para .github/workflows/), o servidor
# responder 204 e o app cair para baixar o APK de novo. O APK
# que o workflow ja publica a cada build carrega dentro dele
# o mesmo bundle e os mesmos assets do OTA (assets/app.config,
# assets/app.manifest e assets/index.android.bundle): sem
# manifesto na release, o servidor extrai a atualizacao do
# APK publicado e serve bundle/assets por dentro, com hash
# conferido arquivo a arquivo. Assim toda build de APK vira
# tambem atualizacao interna, sem passo manual nenhum.
_OTA_APK_CACHE = {"quando": 0.0, "extraido": None}
_OTA_APK_TRAVA = threading.Lock()
_OTA_APK_CACHE_SEGUNDOS = 900
_OTA_APK_MAX_BYTES = 120 * 1024 * 1024
_OTA_BUNDLE_MAX_BYTES = 24 * 1024 * 1024
_OTA_ASSET_MAX_BYTES = 6 * 1024 * 1024
_OTA_TIPOS = {
    ".bundle": "application/javascript",
    ".js": "application/javascript",
    ".json": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
_OTA_NOME_ARQUIVO = re.compile(r"^[a-f0-9]{32}\.[a-z0-9]+$")


def _hash_ota(dados):
    return base64.urlsafe_b64encode(
        hashlib.sha256(dados).digest()).decode().rstrip("=")


def _extrair_ota_do_apk(bruto):
    """Bundle/assets/manifesto de dentro do APK publicado.

    Devolve dict com config, versao, runtime, id deterministico
    do conteudo (mesma conta de app/scripts/publicar-ota.js),
    itens do manifesto e os bytes de cada arquivo, ou None se
    o APK nao tiver a estrutura esperada. Nada e gravado em
    disco: extracao em memoria, com teto de tamanho por item.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(bruto)) as apk:
            nomes = set(apk.namelist())
            obrigatorios = {
                "assets/app.config", "assets/app.manifest",
                "assets/index.android.bundle",
            }
            if not obrigatorios.issubset(nomes):
                return None
            config = json.loads(
                apk.read("assets/app.config").decode("utf-8"))
            embutido = json.loads(
                apk.read("assets/app.manifest").decode("utf-8"))
            info_bundle = apk.getinfo("assets/index.android.bundle")
            if info_bundle.file_size > _OTA_BUNDLE_MAX_BYTES:
                return None
            bundle = apk.read("assets/index.android.bundle")
            # Assets (fontes/imagens) ficam em res/ com nome
            # ofuscado; o manifesto embutido traz o md5 de cada
            # um (packagerHash), que e a chave que o app procura.
            procurados = {}
            for asset in embutido.get("assets") or []:
                chave = str(asset.get("packagerHash") or "")
                tipo = str(asset.get("type") or "").strip(".")
                if _OTA_NOME_ARQUIVO.match(f"{chave}.{tipo}"):
                    procurados[chave] = tipo
            arquivos = {}
            for info in apk.infolist():
                if not info.filename.startswith("res/"):
                    continue
                if info.file_size > _OTA_ASSET_MAX_BYTES:
                    continue
                dados = apk.read(info.filename)
                chave = hashlib.md5(dados).hexdigest()
                if chave in procurados and chave not in arquivos:
                    arquivos[chave] = dados
            if set(arquivos) != set(procurados):
                return None
    except Exception:
        return None
    versao = str(config.get("version") or "")
    runtime = str(config.get("runtimeVersion") or "")
    if not versao or not runtime:
        return None
    chave_bundle = hashlib.md5(bundle).hexdigest()
    itens = {}
    for chave, tipo in sorted(procurados.items()):
        extensao = f".{tipo}"
        itens[chave] = {
            "hash": _hash_ota(arquivos[chave]),
            "key": chave,
            "contentType": _OTA_TIPOS.get(
                extensao, "application/octet-stream"),
            "fileExtension": extensao,
        }
    launch = {
        "hash": _hash_ota(bundle),
        "key": chave_bundle,
        "contentType": "application/javascript",
        "fileExtension": ".bundle",
    }
    arquivos[chave_bundle] = bundle
    semente = hashlib.sha256(
        f"{runtime}:android:".encode()
        + launch["hash"].encode()
        + ",".join(itens[c]["hash"] for c in sorted(itens)).encode()
    ).hexdigest()
    manifesto_id = "-".join([
        semente[:8], semente[8:12], f"5{semente[13:16]}",
        f"{((int(semente[16], 16) & 0x3) | 0x8):x}{semente[17:20]}",
        semente[20:32],
    ])
    criado = embutido.get("commitTime")
    try:
        criado_em = datetime.fromtimestamp(
            int(criado) / 1000, tz=timezone.utc).isoformat(
                timespec="seconds").replace("+00:00", "Z")
    except Exception:
        criado_em = datetime.now(timezone.utc).isoformat(
            timespec="seconds").replace("+00:00", "Z")
    notas = []
    if versao == (getattr(
            settings, "WAYGYM_APP_VERSAO_ATUAL", "") or ""):
        notas = _notas_atualizacao()
    return {
        "id": manifesto_id,
        "createdAt": criado_em,
        "runtimeVersion": runtime,
        "versao": versao,
        "notas": notas,
        "config": config,
        "launch": launch,
        "itens": itens,
        "arquivos": arquivos,
    }


def _ota_do_apk_publicado():
    """Extraido do APK publicado, com cache e trava: baixar o
    APK de novo so quando o cache vence; falha de rede mantem
    o ultimo extraido bom, nunca derruba o app."""
    agora = time.monotonic()
    guardado = _OTA_APK_CACHE["extraido"]
    if guardado and agora - _OTA_APK_CACHE["quando"] \
            < _OTA_APK_CACHE_SEGUNDOS:
        return guardado
    url = getattr(settings, "WAYGYM_APP_ANDROID_URL", "") or ""
    if not url.startswith("https://"):
        return guardado
    with _OTA_APK_TRAVA:
        agora = time.monotonic()
        guardado = _OTA_APK_CACHE["extraido"]
        if guardado and agora - _OTA_APK_CACHE["quando"] \
                < _OTA_APK_CACHE_SEGUNDOS:
            return guardado
        try:
            pedido = urllib.request.Request(
                url, headers={"User-Agent": "WayGym-OTA"})
            with urllib.request.urlopen(pedido, timeout=25) as resp:
                bruto = resp.read(_OTA_APK_MAX_BYTES + 1)
            extraido = None
            if len(bruto) <= _OTA_APK_MAX_BYTES:
                extraido = _extrair_ota_do_apk(bruto)
        except Exception:
            extraido = None
        if extraido:
            _OTA_APK_CACHE["extraido"] = extraido
            _OTA_APK_CACHE["quando"] = agora
            return extraido
        # Falhou: tenta de novo so daqui a pouco, servindo o
        # ultimo bom enquanto isso.
        _OTA_APK_CACHE["quando"] = agora - _OTA_APK_CACHE_SEGUNDOS + 120
        return guardado


def _manifesto_ota_do_apk(request):
    extraido = _ota_do_apk_publicado()
    if not extraido:
        return None
    base = request.build_absolute_uri("/api/app/ota/arquivos/")
    launch = dict(extraido["launch"])
    launch["url"] = f"{base}{launch['key']}.bundle"
    assets = []
    for item in extraido["itens"].values():
        asset = dict(item)
        asset["url"] = f"{base}{asset['key']}{asset['fileExtension']}"
        assets.append(asset)
    return {
        "id": extraido["id"],
        "createdAt": extraido["createdAt"],
        "runtimeVersion": extraido["runtimeVersion"],
        "launchAsset": launch,
        "assets": assets,
        "metadata": {},
        "extra": {
            "expoClient": extraido["config"],
            "waygym": {
                "versao": extraido["versao"],
                "notas": extraido["notas"],
            },
        },
    }


def _resposta_ota(nome_parte, dados):
    corpo = json.dumps(dados, ensure_ascii=False)
    limite = uuid.uuid4().hex
    conteudo = (
        f"--{limite}\r\n"
        f'content-disposition: form-data; name="{nome_parte}"\r\n'
        "content-type: application/json; charset=utf-8\r\n"
        f"\r\n{corpo}\r\n--{limite}--\r\n")
    resposta = HttpResponse(
        conteudo, content_type=f"multipart/mixed; boundary={limite}")
    resposta["expo-protocol-version"] = "1"
    resposta["expo-sfv-version"] = "0"
    resposta["Cache-Control"] = "private, max-age=0"
    return resposta


@csrf_exempt
def ota_manifest(request):
    """Manifesto OTA publico (sem token, sem dado de conta):
    o app pergunta ao abrir e, havendo versao nova de tela/
    logica compativel, baixa so o codigo novo por dentro e
    aplica ao reabrir, sem baixar o aplicativo de novo."""
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    plataforma = (request.headers.get("expo-platform") or "").strip()
    runtime = (request.headers.get("expo-runtime-version")
               or "").strip()
    if plataforma not in ("android", "ios") or not runtime:
        return _erro("Pedido de atualização inválido.", status=400)
    manifesto = _buscar_manifesto_ota(plataforma)
    if not manifesto and plataforma == "android":
        # Sem manifesto na release: extrai do APK publicado,
        # para a atualizacao entrar por dentro do app em vez
        # de cair para baixar o aplicativo de novo.
        manifesto = _manifesto_ota_do_apk(request)
    if not manifesto or manifesto.get("runtimeVersion") != runtime:
        resposta = HttpResponse(status=204)
        resposta["expo-protocol-version"] = "1"
        resposta["expo-sfv-version"] = "0"
        resposta["Cache-Control"] = "private, max-age=0"
        return resposta
    atual = (request.headers.get("expo-current-update-id")
             or "").strip()
    if atual and atual == str(manifesto.get("id")):
        return _resposta_ota(
            "directive", {"type": "noUpdateAvailable"})
    return _resposta_ota("manifest", manifesto)


@csrf_exempt
def ota_arquivo(request, nome):
    """Bundle/asset da atualizacao interna extraido do APK
    publicado. Nome e o md5 do conteudo: arquivo imutavel,
    cache longo, sem dado de conta."""
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    if not _OTA_NOME_ARQUIVO.match(nome or ""):
        return _erro("Arquivo de atualização inválido.", status=404)
    extraido = _ota_do_apk_publicado()
    chave, _, extensao = nome.rpartition(".")
    dados = (extraido or {}).get("arquivos", {}).get(chave)
    if dados is None:
        return _erro("Arquivo de atualização não encontrado.",
                     status=404)
    resposta = HttpResponse(
        dados,
        content_type=_OTA_TIPOS.get(
            f".{extensao}", "application/octet-stream"))
    resposta["Cache-Control"] = "public, max-age=31536000, immutable"
    return resposta


# ---------------------------------------------------------------- login

@csrf_exempt
def login(request):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    username = str(dados.get("username") or "")[:150]
    password = str(dados.get("password") or "")[:512]
    if not username or not password:
        return _erro("Informe usuário e senha.")
    if not _rate_limit(f"login:{ip_cliente(request)}"):
        return _erro(
            "Muitas tentativas. Aguarde um minuto.",
            status=429, codigo="rate_limit")
    try:
        resultado = contas_servicos.autenticar(
            username, password, ip_cliente(request))
    except ErroDominio as erro:
        status = 429 if erro.status == 429 else 401
        return _erro(erro.mensagem, status=status,
                     codigo="login_recusado")
    sessao = resultado.dados.get("sessao") or {}
    if sessao.get("papel") not in ("aluno", "instrutor", "admin"):
        return _erro(
            "Este acesso não é do aplicativo da academia. "
            "Use o sistema web para o seu acesso.",
            status=403, codigo="papel_sem_app")
    try:
        par = tokens.iniciar_sessao(
            sessao, rotulo=str(dados.get("dispositivo") or "")[:80])
    except tokens.ErroTransitorio:
        return _erro_transitorio()
    return _resposta({**par, **_usuario_json(sessao)})


@csrf_exempt
def refresh(request):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    if not _rate_limit(f"refresh:{ip_cliente(request)}"):
        return _erro(
            "Muitas tentativas. Aguarde um minuto.",
            status=429, codigo="rate_limit")
    try:
        rotacao = tokens.rotacionar_refresh(
            str(dados.get("refresh_token") or ""))
    except tokens.ErroTransitorio:
        return _erro_transitorio()
    if rotacao is None:
        return _erro(
            "Sessão expirada. Entre novamente.",
            status=401, codigo="sessao_expirada")
    sessao, par = rotacao
    return _resposta({**par, **_usuario_json(sessao)})


@csrf_exempt
def logout(request):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        dados = {}
    try:
        claims = _autenticar(request)
    except tokens.ErroTransitorio:
        claims = None
    if isinstance(claims, dict):
        tokens.revogar_familia(claims.get("familia"))
    tokens.revogar_por_refresh(str(dados.get("refresh_token") or ""))
    return _resposta({"ok": True})


# ---------------------------------------------------------------- dados

def _documento_mascarado(valor):
    """Documento do proprio aluno, mascarado: so os 2 ultimos
    digitos aparecem no app (Meus dados nao vira vazamento)."""
    digitos = "".join(c for c in str(valor or "") if c.isdigit())
    if len(digitos) < 3:
        return ""
    return f"***.***.***-{digitos[-2:]}"


def _data_cadastro(aluno, claims):
    """Data de cadastro do aluno em dd/mm/aaaa.

    A tabela aluno nao tem coluna de cadastro no DDL atual;
    quando a linha nao traz data, vale a criacao da conta de
    acesso do proprio aluno (auth_user.date_joined), que e
    quando o cadastro dele passou a existir no sistema.
    Nunca inventa: sem nenhuma das duas, vazio honesto.
    """
    bruto = (aluno.get("data_cadastro") or aluno.get("criado_em")
             or aluno.get("created_at"))
    if bruto:
        texto = str(bruto).strip()
        try:
            return datetime.strptime(texto, "%d/%m/%Y").strftime(
                "%d/%m/%Y")
        except ValueError:
            pass
        try:
            return datetime.fromisoformat(
                texto.replace("Z", "+00:00")).strftime("%d/%m/%Y")
        except ValueError:
            return limpar_none(texto)
    try:
        from django.contrib.auth import get_user_model
        usuario = (get_user_model().objects.using(imagens.alias())
                   .filter(pk=claims.get("sub"))
                   .values("date_joined").first())
    except Exception:
        usuario = None
    joined = (usuario or {}).get("date_joined")
    return joined.strftime("%d/%m/%Y") if joined else ""


def _foto_url_app(claims, aluno):
    """Foto do proprio aluno para o app (Bearer, nao sessao).

    Foto guardada sai pela rota do app, versionada pelo hash;
    foto legada so se for https. Sem foto, vazio e o app
    mostra as iniciais.
    """
    academia_id = claims.get("academia_id")
    if academia_id:
        meta = imagens.metadado(
            academia_id, imagens.TIPO_POR_PAPEL["aluno"],
            claims["cod_aluno"])
        if meta:
            versao = (meta.get("hash_sha256") or "")[:12]
            return f"/api/app/v1/eu/foto/?v={versao}"
    legada = limpar_none(aluno.get("foto_url") or aluno.get("foto"))
    return legada if legada.startswith("https://") else ""


def _ator_usuario(claims):
    try:
        from django.contrib.auth import get_user_model
        return (get_user_model().objects.using(lgpd.alias())
                .filter(pk=claims.get("sub")).first())
    except Exception:
        return None


def _ciencia_json(claims, papel, codigo):
    """Ciencia de privacidade/termos ja dada ou pendente.

    Ja dada na versao atual: o app mostra o checkbox marcado
    e desabilitado, como no modal web, e nao pede de novo.
    """
    ciencia = None
    try:
        ciencia = lgpd.ciencia_vigente(
            usuario_id=claims.get("sub"),
            academia_id=claims.get("academia_id"),
            papel=papel, cod_registro=codigo)
    except Exception:
        ciencia = None
    return {
        "dada": ciencia is not None,
        "data": (_serializar(getattr(ciencia, "criado_em", None))
                 if ciencia else None),
        "versao": (getattr(ciencia, "versao", None)
                   if ciencia else None),
        "versao_atual": lgpd.versao_textos(),
    }


def _conferencia_registro(claims, papel, codigo):
    """Conferencia do proprio registro, somente leitura."""
    academia_id = claims.get("academia_id")
    if not academia_id or not onboarding.disponivel():
        return None
    try:
        from ...models_plataforma import ConferenciaCadastro
        return (ConferenciaCadastro.objects.using(onboarding.alias())
                .filter(academia_id=academia_id, papel=papel,
                        cod_registro=codigo).first())
    except Exception:
        return None


_ROTULOS_CAMPO = {
    "nome": "nome", "telefone": "telefone", "email": "e-mail",
    "documento": "CPF", "data_nascimento": "data de nascimento",
    "num_confef": "registro profissional (Confef)",
    "funcao": "função",
}


def _cadastro_json(claims, papel, codigo):
    """Meu cadastro no formato do modal web, campos do papel.

    Aluno: nome, sobrenome, CPF (mascarado; campo vazio no app
    mantem o atual), nascimento, sexo, telefone e e-mail.
    Instrutor: nome, sobrenome, registro profissional, funcao,
    telefone e e-mail. Ciencia ja dada volta marcada.
    """
    reg = None
    try:
        reg = onboarding.registro(papel, codigo)
    except Exception:
        reg = None
    if reg is not None and claims.get("academia_id") and \
            reg.academia_id != claims.get("academia_id"):
        reg = None
    linha = {}
    if reg is None:
        linha = base._linha(papel, f"cod_{papel}", codigo) or {}

    def valor(campo):
        bruto = getattr(reg, campo, None) if reg is not None \
            else linha.get(campo)
        return limpar_none(bruto)

    email = valor("email")
    if email.endswith("@pendente.erpway.local"):
        email = ""
    faltantes = []
    if reg is not None:
        faltantes = onboarding.campos_faltantes(papel, reg)
    conferencia = _conferencia_registro(claims, papel, codigo)
    pendentes_validacao = []
    if conferencia is not None:
        for campo, atributo in (
                ("documento", "documento_pendente"),
                ("telefone", "telefone_pendente"),
                ("email", "email_pendente")):
            if getattr(conferencia, atributo, ""):
                pendentes_validacao.append(campo)
    return {
        "nome": valor("nome"),
        "sobrenome": valor("sobrenome"),
        "documento_mascarado": _documento_mascarado(
            valor("documento")) if papel == "aluno" else "",
        "data_nascimento": _serializar(
            getattr(reg, "data_nascimento", None)
            if reg is not None else linha.get("data_nascimento")),
        "sexo": valor("sexo") if papel == "aluno" else "",
        "num_confef": valor("num_confef")
        if papel == "instrutor" else "",
        "funcao": valor("funcao") if papel == "instrutor" else "",
        "telefone": valor("telefone"),
        "email": email,
        "faltantes": faltantes,
        "faltantes_rotulos": [
            _ROTULOS_CAMPO.get(campo, campo) for campo in faltantes],
        "estado": getattr(conferencia, "estado", "") or "",
        "estado_label": (conferencia.get_estado_display()
                         if conferencia else ""),
        "campos_pendentes": list(
            getattr(conferencia, "campos_pendentes", None) or []),
        "pendentes_validacao": pendentes_validacao,
        "divergencia": getattr(conferencia, "divergencia", "") or "",
        "ciencia": _ciencia_json(claims, papel, codigo),
    }


def _solicitacoes_json(claims, papel, codigo):
    academia_id = claims.get("academia_id")
    if not academia_id or not lgpd.tabelas_disponiveis():
        return []
    try:
        from ...models_plataforma import SolicitacaoTitular
        pedidos = list(SolicitacaoTitular.objects.using(
            lgpd.alias()).filter(
                academia_id=academia_id, papel=papel,
                cod_registro=codigo)[:10])
    except Exception:
        return []
    return [{
        "id": pedido.pk,
        "status": pedido.status,
        "status_label": pedido.get_status_display(),
        "criado_em": _serializar(pedido.criado_em),
        "prazo_resposta": _serializar(
            lgpd.prazo_solicitacao(pedido)),
        "prazo_vencido": lgpd.solicitacao_vencida(pedido),
        "decisao_motivo": pedido.decisao_motivo or "",
    } for pedido in pedidos]


def _conferencia_json(claims, papel, codigo):
    """Cards da tela Conferencia (exportar/excluir/pendencias)."""
    return {
        "papel": papel,
        "cadastro": _cadastro_json(claims, papel, codigo),
        "solicitacoes": _solicitacoes_json(claims, papel, codigo),
        "prazo_solicitacao_dias": lgpd.prazo_solicitacao_dias(),
        "lgpd_disponivel": lgpd.tabelas_disponiveis(),
        "versao_textos": lgpd.versao_textos(),
    }


def _salvar_cadastro(request, claims, papel, codigo, contexto):
    """Salvar cadastro = mesmo servico do modal web.

    Ciencia obrigatoria ao salvar (ja dada nao pede de novo);
    CPF/telefone/e-mail novos so valem depois da validacao da
    administracao, como diz o modal. Pular nao e consentimento.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    academia = _academia(claims.get("academia_id"))
    if academia is None:
        return _erro(
            "Meu cadastro é da academia vinculada; sua sessão "
            "atual não tem academia.", status=403)
    # O servico espera o formato do formulario web: texto e o
    # checkbox da ciencia como "on".
    formulario = {}
    for campo in ("acao", "nome", "sobrenome", "documento",
                  "data_nascimento", "sexo", "num_confef",
                  "funcao", "telefone", "email"):
        valor = dados.get(campo)
        formulario[campo] = "" if valor is None else str(valor)
    ciencia = dados.get("ciencia_privacidade")
    formulario["ciencia_privacidade"] = (
        "on" if ciencia is True or str(ciencia or "").strip().lower()
        in ("on", "1", "true", "sim", "yes") else "")
    resultado = servicos_importacao.completar_cadastro(
        contexto, academia, papel, codigo, formulario,
        _ator_usuario(claims))
    return _resposta({
        "ok": True,
        "mensagem": resultado.mensagem or "Cadastro salvo.",
        "nivel": resultado.dados.get("nivel") or "success",
        "cadastro": _cadastro_json(claims, papel, codigo),
    })


def _solicitar_exclusao(request, claims, papel, codigo, contexto):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    academia = _academia(claims.get("academia_id"))
    if academia is None:
        return _erro(
            "Esta área é da academia vinculada; sua sessão "
            "atual não tem academia.", status=403)
    try:
        _solicitacao, criada = lgpd.solicitar_exclusao(
            academia, papel, codigo, _ator_usuario(claims),
            str(dados.get("motivo") or ""))
    except lgpd.ErroLgpd as erro:
        return _erro(str(erro), status=400)
    if criada and contexto.notificar is not None:
        contexto.notificar(
            [('admin', None)], 'lgpd_exclusao_solicitada',
            'Solicitação de exclusão de dados',
            f'Um {papel} solicitou a exclusão dos próprios '
            'dados pelo app. Decida em Privacidade / Meus dados '
            'dentro do prazo operacional; nada foi apagado ainda.',
            papel, codigo)
    return _resposta({
        "ok": True,
        "criada": criada,
        "mensagem": (
            "Solicitação registrada. A administração da academia "
            "decide e você acompanha o estado aqui; nada foi "
            "apagado ainda." if criada else
            "Já existe uma solicitação pendente sua; ela segue "
            "aguardando a administração."),
        "solicitacoes": _solicitacoes_json(claims, papel, codigo),
    })


def _exportar_dados(request, claims, papel, codigo):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    formato = (request.GET.get("formato") or "json").lower()
    if formato not in ("json", "csv"):
        return _erro("Formato inválido. Use json ou csv.")
    academia_id = claims.get("academia_id")
    if not academia_id:
        return _erro(
            "Esta área é da academia vinculada; sua sessão "
            "atual não tem academia.", status=403)
    try:
        dados = lgpd.exportar_titular(papel, codigo, academia_id)
    except lgpd.ErroLgpd as erro:
        return _erro(str(erro), status=400)
    if formato == "csv":
        conteudo = lgpd.para_csv(dados)
        tipo = "text/csv; charset=utf-8"
    else:
        conteudo = lgpd.para_json(dados)
        tipo = "application/json; charset=utf-8"
    resposta = HttpResponse(conteudo, content_type=tipo)
    resposta["Content-Disposition"] = (
        f'attachment; filename="meus-dados-waygym.{formato}"')
    resposta["Cache-Control"] = "no-store"
    return resposta


def _eu_json(claims, erros, tela, notificacoes):
    # Payload do /eu/ a partir de um dados_perfil ja carregado:
    # o /inicio/ reusa sem reler o perfil inteiro por tela.
    aluno = tela.get("aluno") or {}
    treinos = tela.get("treinos") or []
    exercicios = [ex for t in treinos
                  for ex in t.get("exercicios") or []]
    concluidos = sum(1 for ex in exercicios if ex.get("concluido"))
    return {
        "aluno": {
            "cod_aluno": claims["cod_aluno"],
            "nome": aluno.get("nome_completo")
            or claims.get("nome") or "",
            "academia_nome": claims.get("academia_nome") or "",
            "nome_instrutor": aluno.get("nome_instrutor") or "",
            "status": aluno.get("status") or "",
            # Meu cadastro (tela Meus dados): so dados do proprio
            # aluno; documento vai mascarado do servidor.
            "email": limpar_none(aluno.get("email")),
            "telefone": limpar_none(aluno.get("telefone")),
            "documento_mascarado": _documento_mascarado(
                aluno.get("documento") or aluno.get("cpf")),
            "data_nascimento": _serializar(
                aluno.get("data_nascimento")),
            # Objetivo e metrica do instrutor na ficha, nao
            # campo do cadastro do aluno: nao vai para o app.
            "data_cadastro": _data_cadastro(aluno, claims),
            "foto_url": _foto_url_app(claims, aluno),
        },
        "plano": _plano_json(tela, claims),
        "kpis": {
            "treinos_total": len(treinos),
            "treinos_concluidos": sum(
                1 for t in treinos if t.get("conclusao")),
            "exercicios_total": len(exercicios),
            "exercicios_concluidos": concluidos,
            "progresso_percentual": (
                round(100 * concluidos / len(exercicios))
                if exercicios else 0),
            "dias_restantes_treino": tela.get(
                "dias_restantes_treino"),
            "notificacoes_nao_lidas": notificacoes.get(
                "nao_lidas", 0),
        },
        "treino_hoje": _treino_json(tela.get("treino_hoje")),
        "treino_hoje_eh_hoje": bool(tela.get("treino_hoje_eh_hoje")),
        "ultima_avaliacao": _avaliacao_json(
            tela.get("ultima_avaliacao")),
        "pagamento": {
            "status": tela.get("status") or "",
            "valor_fmt": tela.get("valor_mensalidade_fmt") or "",
            "pix_pendente": _pix_pendente(tela, claims),
        },
        "avisos_carregamento": erros,
        # Meu cadastro no formato do modal web + ciencia.
        "cadastro": _cadastro_json(
            claims, "aluno", claims["cod_aluno"]),
    }


def _treinos_json(tela):
    return {
        "treinos": [_treino_json(t)
                    for t in tela.get("treinos") or []],
        "treino_hoje": _treino_json(tela.get("treino_hoje")),
    }


def _avaliacoes_json(tela):
    return _serializar({
        "avaliacoes": [_avaliacao_json(a)
                       for a in tela.get("avaliacoes") or []],
        "ultima_avaliacao": _avaliacao_json(
            tela.get("ultima_avaliacao")),
        "grafico": {
            "labels": tela.get("grafico_labels") or [],
            "pesos": tela.get("grafico_pesos") or [],
            "imcs": tela.get("grafico_imcs") or [],
        },
        "peso_diferenca": tela.get("peso_diferenca"),
        "imc_diferenca": tela.get("imc_diferenca"),
        "meta_peso": tela.get("meta_peso"),
    })


def _pagamentos_json(tela, claims=None):
    historico = [_pagamento_json(p)
                 for p in tela.get("pagamentos") or []]
    # Historico unico: pagamentos Mercado Pago + cobrancas do
    # aluno (Pix banco direto, boleto, cartao), sem duplicar a
    # mesma cobranca; mais recentes primeiro.
    metodos = _historico_metodos(claims)
    vistos = {p.get("cobranca_id") for p in historico
              if p.get("cobranca_id")}
    for cobranca in metodos.get("cobrancas") or []:
        if cobranca.pk in vistos:
            continue
        vistos.add(cobranca.pk)
        historico.append(_cobranca_historico_json(cobranca))
    if not metodos.get("cobrancas"):
        # Historico de metodos vazio/ilegivel: caminho antigo
        # das cobrancas Pix continua valendo (fail-soft).
        for cobranca in _cobrancas_pix(claims):
            if cobranca.get("cobranca_id") in vistos:
                continue
            vistos.add(cobranca.get("cobranca_id"))
            historico.append(_pagamento_json(cobranca))
    historico.sort(
        key=lambda p: str(p.get("criado_em") or ""), reverse=True)
    return {
        "plano": _plano_json(tela, claims),
        "pagamentos": historico[:30],
        "pix_pendente": _pix_pendente(tela, claims),
        "status": tela.get("status") or "",
        "metodos": _metodos_pagamento(claims),
        "cartao_config": _cartao_config_json(claims),
        "cartao_salvo": _cartao_salvo_json(metodos),
        "boleto_pendente": _boleto_pendente_json(metodos),
    }


def _notificacoes_json(dados, desde=0):
    return {
        "notificacoes": [{
            "id": item.get("id"),
            "tipo": item.get("tipo") or "",
            "titulo": item.get("titulo") or "",
            "mensagem": item.get("mensagem") or "",
            "quando": item.get("quando") or "",
            "criado_em": item.get("quando") or "",
            "lida": bool(item.get("lida")),
            "nova": not item.get("lida"),
        } for item in dados.get("itens") or []],
        "nao_lidas": dados.get("nao_lidas", 0),
        "ultimo_id": dados.get("ultimo_id", desde),
        "disponivel": bool(dados.get("disponivel")),
    }


@_com_aluno
def inicio(request, claims):
    """Abertura do app numa chamada so.

    Antes cada tela (inicio, treino, evolucao, pagamento,
    avisos) chamava um endpoint que relia dados_perfil inteiro;
    trocar de aba somava varias leituras completas e estourava
    o pooler. Aqui um dados_perfil + notificacoes alimentam
    todas as telas; o app guarda em cache curto e so recarrega
    ao puxar para atualizar ou apos uma acao.
    """
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    erros, tela = servicos_telas.dados_perfil(claims["cod_aluno"])
    notificacoes = servicos_notificacoes.listar(
        base.supabase, "aluno", claims["cod_aluno"], 0)
    return _resposta({
        "eu": _eu_json(claims, erros, tela, notificacoes),
        "treinos": _treinos_json(tela)["treinos"],
        "treino_hoje": _treinos_json(tela)["treino_hoje"],
        "avaliacoes": _avaliacoes_json(tela),
        "pagamentos": _pagamentos_json(tela, claims),
        "notificacoes": _notificacoes_json(notificacoes),
    })


@_com_aluno
def eu(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    erros, tela = servicos_telas.dados_perfil(claims["cod_aluno"])
    notificacoes = servicos_notificacoes.listar(
        base.supabase, "aluno", claims["cod_aluno"], 0)
    return _resposta(_eu_json(claims, erros, tela, notificacoes))


@_com_aluno
def eu_contato(request, claims):
    """Aluno altera o proprio e-mail/telefone (Meus dados).

    Mesma trava do web: editar_aluno com eh_proprio_aluno so
    aceita contato (e nome, que aqui vai o atual); documento,
    plano, instrutor e status nao mudam nem via corpo forjado.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    email = str(dados.get("email") or "").strip()
    telefone = str(dados.get("telefone") or "").strip()
    if not email:
        return _erro("Informe seu e-mail.")
    digitos = "".join(c for c in telefone if c.isdigit())
    if len(digitos) < 10 or len(digitos) > 15:
        return _erro("Informe um telefone válido com DDD.")
    linha = base._linha("aluno", "cod_aluno", claims["cod_aluno"])
    if not linha:
        return _erro("Não foi possível concluir.", status=403)

    def revogar(papel, codigo, antes, novos):
        contas_servicos.revogar_convite_se_mudou(
            claims.get("academia_id"), claims.get("sub"), "",
            papel, codigo, antes, novos)

    resultado = academia_servicos.editar_aluno(
        _contexto(claims, request), claims["cod_aluno"],
        {"nome": linha.get("nome") or "", "email": email,
         "telefone": telefone},
        eh_admin=False, eh_proprio_aluno=True,
        revogar_convite_se_mudou=revogar)
    nivel = resultado.dados.get("nivel")
    if nivel == "error":
        return _erro(resultado.mensagem, status=400)
    return _resposta({
        "ok": True,
        "mensagem": "Seus dados foram atualizados.",
        "email": email.lower(), "telefone": telefone,
    })


@_com_aluno
def eu_foto(request, claims):
    """Foto de perfil do proprio aluno: ver (GET) e trocar.

    POST multipart com o arquivo em "foto": mesma validacao e
    recorte do web (JPEG/PNG/WebP ate 5 MB, quadrada, sem
    EXIF), guardada na academia do token. GET devolve os
    bytes so para o titular autenticado pelo app.
    """
    academia_id = claims.get("academia_id")
    tipo = imagens.TIPO_POR_PAPEL["aluno"]
    if request.method == "GET":
        achado = imagens.bytes_imagem(
            academia_id, tipo, claims["cod_aluno"])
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
            academia_id, tipo, claims["cod_aluno"], processada)
    except imagens.ErroImagem as erro:
        return _erro(str(erro), status=400)
    versao = (registro.hash_sha256 or "")[:12]
    return _resposta({
        "ok": True, "mensagem": "Foto de perfil atualizada.",
        "foto_url": f"/api/app/v1/eu/foto/?v={versao}",
    })


@_com_aluno
def eu_foto_remover(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        removida = imagens.remover(
            claims.get("academia_id"),
            imagens.TIPO_POR_PAPEL["aluno"], claims["cod_aluno"])
    except imagens.ErroImagem as erro:
        return _erro(str(erro), status=400)
    return _resposta({
        "ok": True, "removida": bool(removida),
        "mensagem": ("Foto de perfil removida." if removida
                     else "Você não tinha foto de perfil."),
        "foto_url": "",
    })


@_com_aluno
def eu_cadastro(request, claims):
    """Salvar Meu cadastro (formato do modal web, com ciencia)."""
    return _salvar_cadastro(
        request, claims, "aluno", claims["cod_aluno"],
        _contexto(claims, request))


@_com_aluno
def conferencia(request, claims):
    """Conferencia do aluno: pendencias do cadastro dele.

    Os cards de exportar/excluir moram na mesma tela; a
    pendencia leva para Meus dados corrigir o dado errado.
    """
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    return _resposta(_conferencia_json(
        claims, "aluno", claims["cod_aluno"]))


@_com_aluno
def conferencia_exclusao(request, claims):
    return _solicitar_exclusao(
        request, claims, "aluno", claims["cod_aluno"],
        _contexto(claims, request))


@_com_aluno
def conferencia_exportar(request, claims):
    return _exportar_dados(
        request, claims, "aluno", claims["cod_aluno"])


@_com_aluno
def treinos(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    _erros, tela = servicos_telas.dados_perfil(claims["cod_aluno"])
    return _resposta(_treinos_json(tela))


@_com_aluno
def concluir_exercicio(request, claims, cod_exercicio):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    # Conclusao definitiva (regra de Jonathan): nao existe
    # desmarcar, nem pelo app. O servico confere que o exercicio
    # e do treino deste aluno e notifica o instrutor.
    resultado = treinos_servicos.marcar_exercicio(
        _contexto(claims, request), cod_exercicio,
        claims["cod_aluno"], True)
    nivel = resultado.dados.get("nivel")
    if nivel == "error":
        return _erro(resultado.mensagem, status=400)
    return _resposta({
        "ok": True, "concluido": True,
        "mensagem": resultado.mensagem,
    })


@_com_aluno
def catalogo(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    return _resposta({
        "exercicios": treinos_servicos.catalogo_exercicios(),
    })


@_com_aluno
def avaliacoes(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    _erros, tela = servicos_telas.dados_perfil(claims["cod_aluno"])
    return _resposta(_avaliacoes_json(tela))


@_com_aluno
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
        base.supabase, "aluno", claims["cod_aluno"], desde)
    return _resposta(_notificacoes_json(dados, desde))


@_com_aluno
def notificacoes_lidas(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    resultado = servicos_notificacoes.marcar_lidas(
        base.supabase, "aluno", claims["cod_aluno"], dados)
    return _resposta(resultado)


def _push_aparelho(request, claims, papel):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    codigo = (claims.get("sub") if papel == "admin"
              else claims.get(f"cod_{papel}"))
    if dados.get("remover"):
        ok = push.remover(dados.get("token"))
    else:
        ok = push.registrar(
            claims.get("academia_id"), papel, codigo,
            str(dados.get("plataforma") or ""),
            str(dados.get("token") or ""))
    return _resposta({"ok": bool(ok), "push": bool(ok)})


@_com_aluno
def push_aparelho(request, claims):
    return _push_aparelho(request, claims, "aluno")


@_com_aluno
def pagamentos(request, claims):
    recusa = _metodo(request, "GET")
    if recusa:
        return recusa
    _erros, tela = servicos_telas.dados_perfil(claims["cod_aluno"])
    return _resposta(_pagamentos_json(tela, claims))


@_com_aluno
def gerar_pix(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    # Mesmo servico do botao do aluno no web: valor do plano no
    # servidor, gateway da academia (banco direto inclusive),
    # modulo pix_manual e somente-leitura conferidos la dentro.
    contexto = _contexto(claims, request)
    academia = contexto.academia
    contexto.modulos = {
        "pix_manual": (
            academia.modulo_ativo("pix_manual")
            if academia is not None
            else not claims.get("academia_id")),
    }
    resultado = pagamentos_servicos.gerar_pix(
        contexto, claims["cod_aluno"], {})
    dados = resultado.dados
    return _resposta({
        "qr_code": dados.get("qr_code") or "",
        "qr_code_base64": dados.get("qr_code_base64") or "",
        "status": dados.get("status") or "pending",
        "valor": _serializar(dados.get("valor")),
        "valor_fmt": formatar_brl(dados.get("valor")),
        "mp_payment_id": str(dados.get("mp_payment_id") or ""),
        "cobranca_id": dados.get("cobranca_id"),
        "expira_em": dados.get("expira_em"),
        "mensagem": resultado.mensagem,
    })


@_com_aluno
def cancelar_pix(request, claims):
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    mp_payment_id = str(dados.get("mp_payment_id") or "")[:200]
    cobranca_id = dados.get("cobranca_id")
    contexto = _contexto(claims, request)
    if mp_payment_id:
        resultado = pagamentos_servicos.cancelar_pix(
            contexto, claims["cod_aluno"], mp_payment_id)
    else:
        # Banco direto/outro gateway nao tem mp_payment_id:
        # cancela a cobranca Pix do proprio aluno (pelo id ou,
        # sem id, a pendente mais recente dele).
        resultado = metodos_servicos.cancelar_cobranca_pix(
            contexto, claims["cod_aluno"], cobranca_id)
    return _resposta({
        "ok": True,
        "status": resultado.dados.get("status") or "",
        "mensagem": resultado.mensagem,
    })


@_com_aluno
def cancelar_cobranca(request, claims):
    """Cancela Pix/boleto/cartao pendente do proprio aluno."""
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
        cobranca_id = int(dados.get("cobranca_id") or 0)
    except (ValueError, TypeError):
        return _erro("Dados inválidos.")
    if cobranca_id <= 0:
        return _erro("Informe a cobrança para cancelar.")
    resultado = metodos_servicos.cancelar_cobranca(
        _contexto(claims, request), claims["cod_aluno"],
        cobranca_id)
    return _resposta({
        "ok": True,
        "status": resultado.dados.get("status") or "",
        "cobranca_id": cobranca_id,
        "mensagem": resultado.mensagem,
    })


@_com_aluno
def emitir_boleto(request, claims):
    """Boleto hibrido do proprio aluno (endereco no corpo).

    Valor/plano/gateway sao do servidor (servicos_metodos);
    o corpo so carrega o endereco que o provedor exige.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    endereco = dados.get("endereco")
    if isinstance(endereco, dict):
        dados = {**endereco, **{
            k: v for k, v in dados.items() if k != "endereco"}}
    limpos = {
        campo: str(dados.get(campo) or "").strip()[:120]
        for campo in ("cep", "rua", "numero", "bairro",
                      "cidade", "uf")
    }
    resultado = metodos_servicos.emitir_boleto_hibrido(
        _contexto(claims, request), claims["cod_aluno"], limpos)
    return _resposta({
        **_serializar(resultado.dados),
        "mensagem": resultado.mensagem,
    })


# Campos que nunca podem chegar ao servidor: o numero e
# tokenizado no aparelho direto com o provedor (Mercado Pago)
# ou digitado no checkout hospedado dele (demais gateways).
_CAMPOS_CARTAO_PROIBIDOS = {
    "card_number", "numero_cartao", "numero_do_cartao",
    "security_code", "cvv", "cvc", "expiration_month",
    "expiration_year", "validade", "cardholder",
}


def _cartao_token_limpo(dados):
    if _CAMPOS_CARTAO_PROIBIDOS & set(dados):
        return None
    return {
        "card_token_id": str(
            dados.get("card_token_id") or dados.get("token")
            or "").strip()[:200],
        "payment_method_id": str(
            dados.get("payment_method_id") or "").strip()[:40],
        "issuer_id": str(dados.get("issuer_id") or "").strip()[:40],
        "cartao_final": str(
            dados.get("cartao_final") or "").strip()[-4:],
        "parcelas": dados.get("parcelas") or 1,
    }


@_com_aluno
def autorizar_cartao(request, claims):
    """Cartao direto no app: so o token do provedor chega aqui.

    Mercado Pago: token gerado no aparelho com a Public Key da
    academia. Demais gateways: checkout hospedado do provedor
    (url devolvida para o app abrir). Valor/plano/gateway sao
    do servidor; aluno vem do token, nunca do corpo.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
    except ValueError:
        return _erro("Dados inválidos.")
    modo = str(dados.get("modo") or "cartao_recorrente")
    if modo not in ("cartao_recorrente", "cartao_parcelado"):
        return _erro("Confira a forma de pagamento no cartão.")
    limpos = _cartao_token_limpo(dados)
    if limpos is None:
        return _erro(
            "O número do cartão não deve ser enviado ao WayGym. "
            "Atualize o aplicativo e tente de novo.")
    gateway = gateway_mod.gateway_da_academia(
        claims.get("academia_id"))
    contexto = _contexto(claims, request)
    if gateway != "mercadopago":
        resultado = metodos_servicos.cobrar_via_gateway(
            contexto, claims["cod_aluno"],
            {"metodo": modo, "parcelas": limpos["parcelas"]})
        return _resposta({
            **_serializar(resultado.dados),
            "mensagem": resultado.mensagem})
    if modo == "cartao_recorrente":
        resultado = metodos_servicos.autorizar_cartao_recorrente(
            contexto, claims["cod_aluno"], limpos)
    else:
        resultado = metodos_servicos.pagar_cartao_parcelado(
            contexto, claims["cod_aluno"], limpos)
    return _resposta({
        **_serializar(resultado.dados),
        "mensagem": resultado.mensagem})


@_com_aluno
def cancelar_cartao(request, claims):
    """Cancela o cartao recorrente do proprio aluno.

    A assinatura precisa ser deste aluno, desta academia e
    do metodo cartao_recorrente; id de outro aluno nao existe
    para este pedido (404), nunca cancela no escuro.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    try:
        dados = _corpo(request)
        assinatura_id = int(dados.get("assinatura_id") or 0)
    except (ValueError, TypeError):
        return _erro("Dados inválidos.")
    if assinatura_id <= 0:
        return _erro("Informe o cartão salvo para cancelar.")
    historico = _historico_metodos(claims)
    propria = next(
        (a for a in historico.get("assinaturas") or []
         if a.pk == assinatura_id
         and getattr(a, "metodo", "") == "cartao_recorrente"),
        None)
    if propria is None:
        return _erro("Cartão salvo não encontrado.", status=404)
    resultado = metodos_servicos.cancelar_assinatura(
        _contexto(claims, request), claims["cod_aluno"],
        assinatura_id)
    return _resposta({
        "ok": True,
        "assinatura_id": assinatura_id,
        "status": "cancelada",
        "mensagem": resultado.mensagem,
    })


@_com_aluno
def solicitar_plano_anual(request, claims):
    """Interesse do aluno no plano anual (card da previa).

    A troca de plano e feita com a academia: o app registra o
    pedido e avisa o admin (nunca o instrutor, e assunto
    financeiro). Repetir em 24h nao duplica o aviso.
    """
    recusa = _metodo(request, "POST")
    if recusa:
        return recusa
    chave = (f"app-plano-anual:{claims.get('academia_id')}:"
             f"{claims['cod_aluno']}")
    try:
        ja_pediu = bool(cache.get(chave))
    except Exception:
        ja_pediu = False
    if ja_pediu:
        return _resposta({
            "ok": True,
            "ja_solicitado": True,
            "mensagem": "Seu pedido já foi enviado à academia.",
        })
    contexto = _contexto(claims, request)
    nome = claims.get("nome") or "Aluno"
    gravadas = contexto.notificar_admin(
        "plano_anual",
        "Interesse no plano anual",
        f"{nome} pediu pelo app para migrar para o plano anual "
        "(2 meses grátis). A troca é feita com a academia.",
        entidade="aluno",
        entidade_codigo=claims["cod_aluno"],
    )
    if not gravadas:
        # Academia com notificacoes desligadas: nao finge envio.
        return _resposta({
            "ok": False,
            "ja_solicitado": False,
            "mensagem": "Fale com a recepção da sua academia "
                        "para migrar para o plano anual.",
        })
    try:
        cache.set(chave, 1, timeout=24 * 60 * 60)
    except Exception:
        pass
    return _resposta({
        "ok": True,
        "ja_solicitado": False,
        "mensagem": "Pedido enviado à academia.",
    })
