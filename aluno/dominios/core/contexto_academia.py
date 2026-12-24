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
    return {
        "academia_nome_sessao": nome or None,
        "somente_leitura": bool(
            getattr(request, "somente_leitura", False)),
        "trial_termina_em": getattr(
            request, "trial_termina_em", None),
        "pix_manual_ativo": bool(
            getattr(request, "pix_manual_ativo", True)),
    }
