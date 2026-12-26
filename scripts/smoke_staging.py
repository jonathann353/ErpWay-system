"""Smoke de staging contra a URL publica, sem credencial.

Uso:  python scripts/smoke_staging.py https://erpway-staging.onrender.com

Confere, com evidência impressa por item: /healthz/ (ambiente
staging, banco ok, cache compartilhado), pagina inicial/login,
privacidade/termos, estático servido pelo WhiteNoise (200) e
redirect HTTP->HTTPS quando a URL for https. Sai com codigo 1 se
qualquer item falhar. Nao faz login, nao envia e-mail, nao gera Pix:
essas provas sao manuais, pelo roteiro em docs/operacao/staging.md.
"""

import re
import sys
import urllib.error
import urllib.request


def buscar(url, seguir=True):
    class SemRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(),
        *([] if seguir else [SemRedirect()]))
    pedido = urllib.request.Request(
        url, headers={"User-Agent": "erpway-smoke/1"})
    try:
        with opener.open(pedido, timeout=20) as resposta:
            return resposta.status, resposta.headers, resposta.read()
    except urllib.error.HTTPError as erro:
        return erro.code, erro.headers, erro.read()


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    base = sys.argv[1].rstrip("/")
    falhas = []

    def conferir(nome, ok, detalhe=""):
        print(f"[{'OK' if ok else 'FALHA'}] {nome} {detalhe}".strip())
        if not ok:
            falhas.append(nome)

    status, _h, corpo = buscar(f"{base}/healthz/")
    texto = corpo.decode("utf-8", "replace")
    conferir("healthz 200", status == 200, f"({status}) {texto[:160]}")
    conferir("healthz ambiente staging",
             '"ambiente": "staging"' in texto)
    conferir("healthz banco ok", '"banco": "ok"' in texto)
    conferir("healthz cache compartilhado (Redis)",
             '"cache_compartilhado": true' in texto)

    for caminho in ("/", "/privacidade/", "/termos/"):
        status, _h, corpo = buscar(f"{base}{caminho}")
        conferir(f"GET {caminho}", status in (200, 302, 410),
                 f"({status})")
        if caminho == "/" and status == 200:
            achado = re.search(
                rb'(?:href|src)="(/static/[^"]+)"', corpo)
            if achado:
                estatico = achado.group(1).decode()
                s2, h2, _c = buscar(f"{base}{estatico}")
                conferir(f"estatico {estatico}", s2 == 200,
                         f"({s2}, cache={h2.get('Cache-Control')})")
            else:
                conferir("estatico referenciado na pagina", False,
                         "(nenhum /static/ encontrado)")

    if base.startswith("https://"):
        http = "http://" + base[len("https://"):]
        status, cabecalhos, _c = buscar(f"{http}/healthz/",
                                        seguir=False)
        destino = cabecalhos.get("Location", "")
        conferir("redirect HTTP->HTTPS",
                 status in (301, 302, 307, 308)
                 and destino.startswith("https://"),
                 f"({status} -> {destino})")

    print("SMOKE " + ("VERDE" if not falhas
                      else f"VERMELHO: {', '.join(falhas)}"))
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
