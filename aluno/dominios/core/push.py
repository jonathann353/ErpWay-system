"""Push com o app fechado (FCM Android, gratuito).

Sem credencial configurada ou sem a migration 0022 aplicada,
tudo degrada em silencio honesto: a notificacao interna ja foi
gravada e o aviso dentro do app continua. A credencial de envio
mora so na variavel FIREBASE_SERVICE_ACCOUNT_JSON do servidor,
nunca no repositorio nem no chat.
"""

import json
import logging
import time

import jwt
import requests
from django.conf import settings
from django.db import DatabaseError
from django.utils import timezone

logger = logging.getLogger(__name__)
# Canal criado pelo app (app/src/lib/push.ts) e declarado como
# padrao no plugin: sem channel_id o Android pode descartar ou
# esconder o aviso num canal generico de baixa importancia.
CANAL = "avisos"
_cache_token = {"valor": "", "expira": 0}


def _modelo():
    from ...models_plataforma import AparelhoPush
    return AparelhoPush


def registrar(academia_id, papel, codigo, plataforma, token):
    """Registra/atualiza o aparelho do dono da sessao."""
    token = (token or "").strip()
    if papel not in ("aluno", "instrutor") or not codigo:
        return False
    if plataforma not in ("android", "ios"):
        return False
    if not (20 <= len(token) <= 4096):
        return False
    try:
        _modelo().objects.update_or_create(
            token=token,
            defaults={
                "academia_id": academia_id, "papel": papel,
                "codigo": int(codigo), "plataforma": plataforma,
                "ativo": True, "ultimo_uso_em": timezone.now(),
            })
    except (DatabaseError, ValueError):
        logger.exception("Falha ao registrar aparelho de push")
        return False
    logger.info("Aparelho de push registrado: %s/%s academia %s",
                papel, codigo, academia_id)
    return True


def remover(token):
    token = (token or "").strip()
    if not token:
        return False
    try:
        _modelo().objects.filter(token=token).update(ativo=False)
    except DatabaseError:
        logger.exception("Falha ao remover aparelho de push")
        return False
    return True


def _conta_servico():
    bruto = getattr(settings, "FIREBASE_SERVICE_ACCOUNT_JSON", "")
    if not bruto:
        logger.error("Push sem FIREBASE_SERVICE_ACCOUNT_JSON: "
                     "variavel ausente no servidor")
        return None
    try:
        texto = str(bruto).strip()
        conta = json.loads(texto)
        if isinstance(conta, str):  # colado com codificacao dupla
            conta = json.loads(conta)
    except (TypeError, ValueError):
        logger.error("Push FIREBASE_SERVICE_ACCOUNT_JSON invalido: "
                     "nao e o JSON da chave de servico")
        return None
    if isinstance(conta, dict) and isinstance(
            conta.get("private_key"), str):
        conta["private_key"] = conta["private_key"].replace(
            "\\n", "\n")
    if not isinstance(conta, dict) or not conta.get("project_id") or not conta.get("client_email") \
            or not conta.get("private_key"):
        logger.error(
            "Push FIREBASE_SERVICE_ACCOUNT_JSON incompleto: "
            "faltam project_id/client_email/private_key")
        return None
    return conta


def _token_acesso(conta):
    agora = int(time.time())
    if _cache_token["valor"] and _cache_token["expira"] > agora + 60:
        return _cache_token["valor"]
    afirmacao = jwt.encode({
        "iss": conta["client_email"], "sub": conta["client_email"],
        "aud": "https://oauth2.googleapis.com/token",
        "iat": agora, "exp": agora + 3600,
        "scope": "https://www.googleapis.com/auth/firebase.messaging",
    }, conta["private_key"], algorithm="RS256")
    resposta = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": afirmacao,
        }, timeout=10)
    resposta.raise_for_status()
    dados = resposta.json()
    _cache_token["valor"] = dados["access_token"]
    _cache_token["expira"] = agora + int(dados.get("expires_in", 3600))
    return _cache_token["valor"]


def enviar_linhas(academia_id, linhas):
    """Envia push das notificacoes recem-gravadas (aluno/instrutor).

    Admin nao tem app nesta fase: pagamento continua so no sino
    web. Falha de push nunca derruba a operacao ja gravada.
    """
    # Log de entrada sempre: sem ele, "nenhuma linha Push" nao
    # distingue credencial ausente de notificacao nao gerada.
    logger.info(
        "Push: %s notificacao(oes) academia %s",
        len(linhas or []), academia_id)
    conta = _conta_servico()
    if conta is None:
        return 0
    enviados = 0
    for linha in linhas or []:
        papel = linha.get("destinatario_papel")
        codigo = linha.get("destinatario_codigo")
        if papel not in ("aluno", "instrutor") or not codigo:
            continue
        try:
            aparelhos = list(_modelo().objects.filter(
                academia_id=academia_id, papel=papel,
                codigo=codigo, ativo=True,
                plataforma="android"))
        except DatabaseError:
            logger.exception("Push sem tabela de aparelhos")
            return enviados
        if not aparelhos:
            logger.warning(
                "Push sem aparelho registrado: %s/%s academia %s",
                papel, codigo, academia_id)
        for aparelho in aparelhos:
            try:
                resposta = requests.post(
                    "https://fcm.googleapis.com/v1/projects/"
                    f"{conta['project_id']}/messages:send",
                    headers={
                        "Authorization":
                            f"Bearer {_token_acesso(conta)}",
                        "Content-Type": "application/json",
                    },
                    json={"message": {
                        "token": aparelho.token,
                        "notification": {
                            "title": linha.get("titulo") or "WayGym",
                            "body": linha.get("mensagem") or "",
                        },
                        "data": {
                            "tipo": str(linha.get("tipo") or ""),
                            "abrir": "avisos",
                            "channelId": CANAL,
                            "title": linha.get("titulo") or "WayGym",
                            "message": linha.get("mensagem") or "",
                        },
                        "android": {
                            "priority": "high",
                            "notification": {"channel_id": CANAL},
                        },
                    }}, timeout=10)
                if resposta.status_code == 200:
                    logger.info("Push FCM aceito: %s/%s", papel, codigo)
                    enviados += 1
                    aparelho.ultimo_uso_em = timezone.now()
                    aparelho.save(update_fields=[
                        "ultimo_uso_em", "atualizado_em"])
                elif resposta.status_code in (400, 404):
                    # Token morto (app desinstalado): desliga.
                    aparelho.ativo = False
                    aparelho.save(update_fields=[
                        "ativo", "atualizado_em"])
                else:
                    logger.error(
                        "FCM respondeu %s: %s", resposta.status_code,
                        (resposta.text or "")[:300])
            except Exception:
                logger.exception("Falha ao enviar push")
    return enviados
