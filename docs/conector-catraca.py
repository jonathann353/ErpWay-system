#!/usr/bin/env python3
"""Conector WayGym de catraca (roda na recepcao da academia).

Um programa so, sem instalar nada alem do Python: ele pergunta
ao WayGym se a credencial pode passar, sincroniza a lista de
autorizados para funcionar sem internet e, no modo rele, pulsa
o rele de rede/USB que destrava a catraca antiga.

Uso:
    python conector-catraca.py --servidor https://SEU-WAYGYM \
        --chave wg_... [--rele-url http://192.168.0.60/rele] \
        [--porta 8765]

O leitor da catraca/recepcao chama, na rede local:
    POST http://localhost:8765/passagem
    {"identificador": "123", "direcao": "entrada",
     "metodo": "facial"}
e recebe {"liberado": true, "motivo": "...", ...}. Liberado no
modo rele, o conector pulsa o rele sozinho.

Sem internet vale a politica da tela Acesso: ultima lista
sincronizada (padrao), liberar todo mundo ou bloquear.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CACHE = Path(__file__).with_name("conector-catraca-cache.json")


class Conector:
    def __init__(self, servidor, chave, rele_url=""):
        self.base = servidor.rstrip("/") + "/api/acesso/v1"
        self.chave = chave
        self.rele_url = rele_url
        self.cache = self._ler_cache()

    def _ler_cache(self):
        try:
            return json.loads(CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"offline": "ultima_lista", "pessoas": []}

    def _chamar(self, caminho, dados=None):
        pedido = urllib.request.Request(
            self.base + caminho,
            data=(json.dumps(dados).encode("utf-8")
                  if dados is not None else None),
            headers={"Authorization": f"Bearer {self.chave}",
                     "Content-Type": "application/json"},
            method="POST" if dados is not None else "GET")
        with urllib.request.urlopen(pedido, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def sincronizar(self):
        lista = self._chamar("/sincronizar/")
        if "pessoas" in lista:
            self.cache = lista
            CACHE.write_text(
                json.dumps(lista, ensure_ascii=False),
                encoding="utf-8")
        return lista

    def _decidir_offline(self, identificador, direcao):
        politica = self.cache.get("offline", "ultima_lista")
        if direcao == "saida":
            return {"liberado": True, "motivo": "Saída liberada.",
                    "offline": True}
        if politica == "liberar":
            return {"liberado": True, "offline": True,
                    "motivo": "Sem internet: liberado pela "
                              "política da academia."}
        if politica == "bloquear":
            return {"liberado": False, "offline": True,
                    "motivo": "Sem internet: bloqueado pela "
                              "política da academia."}
        hoje = time.strftime("%Y-%m-%d")
        texto = str(identificador or "").strip().lower()
        digitos = "".join(c for c in texto if c.isdigit())
        for pessoa in self.cache.get("pessoas", []):
            ids = [str(i).lower()
                   for i in pessoa.get("identificadores", []) if i]
            if texto in ids or (digitos and digitos in ids):
                valido_ate = pessoa.get("valido_ate")
                if valido_ate and valido_ate < hoje:
                    return {"liberado": False, "offline": True,
                            "nome": pessoa.get("nome", ""),
                            "motivo": "Mensalidade vencida além "
                                      "da carência (lista offline)."}
                return {"liberado": True, "offline": True,
                        "nome": pessoa.get("nome", ""),
                        "motivo": "Acesso liberado (lista offline)."}
        return {"liberado": False, "offline": True,
                "motivo": "Credencial não reconhecida "
                          "(lista offline)."}

    def _pulsar_rele(self, resultado):
        if not (self.rele_url and resultado.get("liberado")):
            return
        corpo = json.dumps({
            "canal": resultado.get("rele_canal", 1),
            "pulso_ms": resultado.get("rele_pulso_ms", 500),
        }).encode("utf-8")
        pedido = urllib.request.Request(
            self.rele_url, data=corpo,
            headers={"Content-Type": "application/json"},
            method="POST")
        try:
            urllib.request.urlopen(pedido, timeout=5).read()
        except (OSError, urllib.error.URLError):
            resultado["motivo"] += (
                " (relé não respondeu: confira o endereço)")

    def passagem(self, dados):
        try:
            resultado = self._chamar("/decidir/", dados)
        except (OSError, urllib.error.URLError, ValueError):
            resultado = self._decidir_offline(
                dados.get("identificador"),
                dados.get("direcao", "entrada"))
        self._pulsar_rele(resultado)
        return resultado


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--servidor", required=True)
    parser.add_argument("--chave", required=True)
    parser.add_argument("--rele-url", default="")
    parser.add_argument("--porta", type=int, default=8765)
    args = parser.parse_args()
    conector = Conector(args.servidor, args.chave, args.rele_url)
    try:
        lista = conector.sincronizar()
        print(f"Lista sincronizada: "
              f"{len(lista.get('pessoas', []))} pessoa(s).")
    except (OSError, urllib.error.URLError, ValueError):
        print("Sem internet na subida: usando a última lista.")

    class Manipulador(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            tamanho = int(self.headers.get("Content-Length") or 0)
            try:
                dados = json.loads(
                    self.rfile.read(tamanho) or b"{}")
            except ValueError:
                dados = {}
            if self.path.rstrip("/") == "/sincronizar":
                try:
                    resultado = conector.sincronizar()
                except (OSError, urllib.error.URLError, ValueError):
                    resultado = {"offline": True,
                                 "motivo": "Sem internet."}
            else:
                resultado = conector.passagem(dados)
            corpo = json.dumps(
                resultado, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

    print(f"Conector ouvindo em http://localhost:{args.porta} "
          "(POST /passagem, POST /sincronizar). Ctrl+C para sair.")
    HTTPServer(("127.0.0.1", args.porta), Manipulador).serve_forever()


if __name__ == "__main__":
    main()
