"""Estado da academia da sessao para as telas (B04).

O middleware revalida a academia a cada requisicao e deixa o
estado no request; este processor so expoe para o template o
banner de somente leitura e a disponibilidade do Pix manual.
A trava real e do servidor (middleware/views), nao da tela.
"""


def estado_academia(request):
    # Nome exibido nas telas da academia: nasce do tenant
    # revalidado no servidor (middleware), nunca de parametro do
    # cliente. Dono/login/legado sem academia: None, e o template
    # mantem Way Systems. A sessao guarda academia_nome desde o
    # login; ela so entra como reserva nas rotas livres do
    # bloqueio (meus-dados), onde o middleware nao revalida.
    academia = getattr(request, "academia_obj", None)
    nome = getattr(academia, "nome", None)
    if not nome:
        sessao = getattr(request, "session", {}) or {}
        if (sessao.get("papel") in ("admin", "instrutor", "aluno")
                and sessao.get("academia_id")):
            nome = sessao.get("academia_nome")
    contexto = {
        "academia_nome_sessao": nome or None,
        "somente_leitura": bool(
            getattr(request, "somente_leitura", False)),
        "trial_termina_em": getattr(
            request, "trial_termina_em", None),
        "pix_manual_ativo": bool(
            getattr(request, "pix_manual_ativo", False)),
        "csp_nonce": getattr(request, "csp_nonce", ""),
    }
    from django.conf import settings
    contexto["app_android_url"] = getattr(
        settings, "WAYGYM_APP_ANDROID_URL", "")
    contexto["app_ios_url"] = getattr(
        settings, "WAYGYM_APP_IOS_URL", "")
    contexto.update(_assinatura_da_sessao(request, academia))
    contexto.update(_imagens_da_sessao(request, academia))
    contexto.update(_modal_completar_cadastro(request, academia))
    return contexto


def _imagens_da_sessao(request, academia):
    """Logo da academia e foto da pessoa, so URLs versionadas.

    Uma consulta de metadados (sem bytes) por pagina da
    academia; dono/login/legado sem academia nao consultam
    nada e o template mantem o fallback W/iniciais. Antes da
    migration 0013, mapa vazio e nenhuma tela quebra.
    """
    sessao = getattr(request, "session", {}) or {}
    papel = sessao.get("papel")
    if papel not in ("admin", "instrutor", "aluno"):
        return {}
    academia_id = getattr(academia, "pk", None) or \
        sessao.get("academia_id")
    if not academia_id:
        return {}
    codigo = {
        "aluno": sessao.get("cod_aluno"),
        "instrutor": sessao.get("cod_instrutor"),
        "admin": sessao.get("user_id"),
    }.get(papel)
    try:
        from . import imagens
        logo_url, minha_url = imagens.urls_da_sessao(
            academia_id, papel, codigo)
    except Exception:
        return {}
    return {
        "academia_logo_url": logo_url,
        "minha_foto_url": minha_url,
        "imagens_disponiveis": imagens.disponivel(),
    }


_TELAS_MODAL_CADASTRO = {
    "perfil", "dashboard_instrutor", "conferencia_instrutor",
    "meus_dados",
}


def _modal_completar_cadastro(request, academia):
    """Dados do modal Meu cadastro, so nas telas da pessoa.

    Fora dessas telas nao consulta nada (o polling de
    notificacoes nao paga a consulta). Registro de outra
    academia nao entra: tenant revalidado no servidor.
    """
    sessao = getattr(request, "session", {}) or {}
    papel = sessao.get("papel")
    rota = getattr(getattr(request, "resolver_match", None),
                   "url_name", None)
    if papel not in ("aluno", "instrutor") or \
            rota not in _TELAS_MODAL_CADASTRO or academia is None:
        return {}
    codigo = sessao.get(
        "cod_aluno" if papel == "aluno" else "cod_instrutor")
    if not codigo:
        return {}
    try:
        from ..academia import onboarding
        reg = onboarding.registro(papel, codigo)
        if reg is None or reg.academia_id != academia.pk:
            return {}
        valores = {
            campo: getattr(reg, campo, None)
            for campo in ("nome", "sobrenome", "documento",
                          "data_nascimento", "sexo", "num_confef",
                          "funcao", "telefone", "email")
        }
        erro = None
        campos_invalidos = []
        aberto = request.GET.get("cadastro") == "aberto"
        guardado = sessao.pop("completar_cadastro_erro", None) \
            if aberto else None
        if guardado:
            valores.update(guardado.get("valores") or {})
            erro = guardado.get("erro")
            campos_invalidos = guardado.get("campos_invalidos") or []
        from . import lgpd
        ciencia = lgpd.ciencia_vigente(
            usuario_id=sessao.get("user_id"),
            academia_id=academia.pk, papel=papel,
            cod_registro=codigo)
        return {
            "completar_ciencia": ciencia,
            "completar_ciencia_versao": lgpd.versao_textos(),
            "completar_papel": papel,
            "completar_registro": reg,
            "completar_valores": valores,
            "completar_faltantes": onboarding.campos_faltantes(
                papel, reg),
            "completar_aberto": aberto,
            "completar_erro": erro,
            "completar_campos_invalidos": campos_invalidos,
        }
    except Exception:
        return {}


def _assinatura_da_sessao(request, academia):
    """Assinatura SaaS so para o admin da propria academia."""
    sessao = getattr(request, "session", {}) or {}
    if sessao.get("papel") != "admin" or academia is None \
            or not getattr(academia, "pk", None):
        return {}
    try:
        from ..plataforma import cobranca_saas
        return {"assinatura_saas": cobranca_saas.resumo(academia)}
    except Exception:
        return {}
