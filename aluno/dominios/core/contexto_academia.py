"""Estado da academia da sessao para as telas (B04).

O middleware revalida a academia a cada requisicao e deixa o
estado no request; este processor so expoe para o template o
banner de somente leitura e a disponibilidade do Pix manual.
A trava real e do servidor (middleware/views), nao da tela.
"""


def estado_academia(request):
    return {
        "somente_leitura": bool(
            getattr(request, "somente_leitura", False)),
        "trial_termina_em": getattr(
            request, "trial_termina_em", None),
        "pix_manual_ativo": bool(
            getattr(request, "pix_manual_ativo", True)),
    }
