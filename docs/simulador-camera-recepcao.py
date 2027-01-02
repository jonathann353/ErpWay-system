#!/usr/bin/env python3
"""Simulador da camera de recepcao do WayGym (roda no PC).

Usa uma webcam comum -- inclusive o celular conectado ao PC por
USB/Wi-Fi com aplicativo de webcam (DroidCam, Iriun e afins),
que para o PC aparece como camera -- como se fosse a camera da
academia. O simulador desenha a area demarcada, detecta a
presenca de um rosto dentro dela e, ao confirmar a passagem,
pergunta a decisao ao WayGym pela mesma API de acesso das
catracas. A presenca fica registrada no historico de acessos
com o metodo ``camera_recepcao``.

O que esta simulacao prova: camera -> area demarcada ->
deteccao de presenca -> decisao do WayGym -> presenca marcada,
com anti-duplicidade (a mesma pessoa parada na area nao marca
de novo; precisa sair da area e respeitar o cooldown).

O que ela NAO faz: reconhecimento facial. Nenhuma imagem sai
do PC, nenhum quadro e salvo e nenhum modelo de rosto e
criado. A identificacao na simulacao vem do codigo do aluno
de teste (``--identificador``) ou de um QR lido pela camera
(``--qr``). Identificar pelo rosto de verdade e o passo de
bancada seguinte, com consentimento do aluno (LGPD) e a
biblioteca/fornecedor escolhidos com o equipamento.

Uso (teste de conexao, sem camera):
    python docs/simulador-camera-recepcao.py --teste-sem-camera \
        --servidor http://127.0.0.1:8000 --chave wg_... \
        --identificador CODIGO_DO_ALUNO

Uso (celular como webcam):
    pip install opencv-python
    python docs/simulador-camera-recepcao.py --listar-cameras
    python docs/simulador-camera-recepcao.py --camera 1 \
        --servidor http://127.0.0.1:8000 --chave wg_... \
        --identificador CODIGO_DO_ALUNO

Na janela da camera: Q sai, R rearma a area na hora.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

METODO = "camera_recepcao"


class Zona:
    """Area demarcada como fracao do quadro (0 a 1)."""

    def __init__(self, x1=0.30, y1=0.15, x2=0.70, y2=0.90):
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2

    def retangulo(self, largura, altura):
        return (int(self.x1 * largura), int(self.y1 * altura),
                int(self.x2 * largura), int(self.y2 * altura))

    def contem_centro(self, caixa, largura, altura):
        """Caixa (x, y, w, h): o centro dela esta na area?"""
        x, y, w, h = caixa
        cx = (x + w / 2) / largura if largura else 0
        cy = (y + h / 2) / altura if altura else 0
        return self.x1 <= cx <= self.x2 and self.y1 <= cy <= self.y2


class MaquinaPassagem:
    """Confirma a passagem uma vez e exige sair da area.

    ``observar(presente, agora)`` devolve True so no quadro em
    que a passagem se confirma: presenca seguida por
    ``quadros_confirmacao`` quadros, fora do cooldown da
    ultima marcacao. Depois disso a pessoa precisa sair da
    area por ``quadros_saida`` quadros para rearmar -- parada
    na frente da camera, ela nao marca presenca de novo.
    """

    def __init__(self, quadros_confirmacao=5, quadros_saida=10,
                 cooldown_seg=60):
        self.quadros_confirmacao = max(1, quadros_confirmacao)
        self.quadros_saida = max(1, quadros_saida)
        self.cooldown_seg = max(0, cooldown_seg)
        self.estado = "fora"
        self._dentro = 0
        self._fora = 0
        self.ultimo_disparo = None

    def rearmar(self):
        self.estado = "fora"
        self._dentro = 0
        self._fora = 0

    def observar(self, presente, agora=None):
        agora = time.monotonic() if agora is None else agora
        if self.estado == "fora":
            if not presente:
                self._dentro = 0
                return False
            self._dentro += 1
            if self._dentro < self.quadros_confirmacao:
                return False
            # Confirmou: entra no estado "dentro" mesmo se o
            # cooldown barrar o disparo, para nao disparar
            # depois com a pessoa ainda parada na area.
            self.estado = "dentro"
            self._fora = 0
            if (self.ultimo_disparo is not None
                    and agora - self.ultimo_disparo
                    < self.cooldown_seg):
                return False
            self.ultimo_disparo = agora
            return True
        # estado "dentro": so rearma depois de sair da area.
        if presente:
            self._fora = 0
            return False
        self._fora += 1
        if self._fora >= self.quadros_saida:
            self.rearmar()
        return False


def montar_payload(identificador, direcao="entrada"):
    return {
        "identificador": str(identificador or "").strip(),
        "direcao": direcao if direcao in {"entrada", "saida"}
        else "entrada",
        "metodo": METODO,
    }


def chamar_decidir(servidor, chave, payload, abrir=None):
    """Pergunta a decisao ao WayGym; sem fingir liberacao."""
    abrir = abrir or urllib.request.urlopen
    pedido = urllib.request.Request(
        servidor.rstrip("/") + "/api/acesso/v1/decidir/",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {chave}",
                 "Content-Type": "application/json"},
        method="POST")
    try:
        with abrir(pedido, timeout=10) as resp:
            corpo = resp.read().decode("utf-8", "replace")
            status = getattr(resp, "status", None) or getattr(
                resp, "code", "?")
    except urllib.error.HTTPError as erro:
        corpo = erro.read().decode("utf-8", "replace")
        status = erro.code
    except (OSError, urllib.error.URLError):
        return {"liberado": False,
                "motivo": "Sem conexao com o WayGym: confira o "
                          "endereco do servidor e se ele esta "
                          "no ar. Nada foi marcado."}
    try:
        dados = json.loads(corpo)
    except ValueError:
        dados = None
    if not isinstance(dados, dict):
        # Resposta HTML (ex.: redirect de login de uma versao
        # antiga do servidor) nao e falta de conexao: dizer o
        # erro real para nao mandar conferir o que esta certo.
        return {"liberado": False,
                "motivo": f"WayGym respondeu HTTP {status} sem "
                          "JSON: confira se o endereco e o do "
                          "WayGym e se o servidor esta atualizado "
                          "(git pull e reiniciar). Nada foi "
                          "marcado."}
    return dados


def registrar_passagem(servidor, chave, identificador,
                       direcao="entrada", dry_run=False,
                       abrir=None):
    payload = montar_payload(identificador, direcao)
    if dry_run:
        return {"liberado": None, "simulado": True,
                "payload": payload,
                "motivo": "Dry-run: nada foi enviado ao WayGym."}
    resultado = chamar_decidir(servidor, chave, payload,
                               abrir=abrir)
    resultado["payload"] = payload
    return resultado


def _mostrar_resultado(resultado):
    if resultado.get("simulado"):
        print("DRY-RUN:", json.dumps(
            resultado["payload"], ensure_ascii=False))
        print(resultado["motivo"])
        return
    nome = resultado.get("nome") or "sem identificacao"
    estado = "LIBERADO" if resultado.get("liberado") else "BLOQUEADO"
    print(f"\a[{estado}] {nome} -- {resultado.get('motivo', '')}")


def teste_sem_camera(args):
    """Sequencia sintetica: confirma uma passagem so."""
    maquina = MaquinaPassagem(
        quadros_confirmacao=args.quadros,
        cooldown_seg=args.cooldown)
    disparos = 0
    # Pessoa entra, fica parada (nao pode marcar de novo),
    # sai e volta dentro do cooldown (anti-duplicidade).
    sequencia = ([False] * 3 + [True] * 30 + [False] * 15
                 + [True] * 30)
    for indice, presente in enumerate(sequencia):
        if maquina.observar(presente, agora=indice * 0.1):
            disparos += 1
            resultado = registrar_passagem(
                args.servidor, args.chave, args.identificador,
                direcao=args.direcao, dry_run=args.dry_run)
            _mostrar_resultado(resultado)
    print(f"Passagens disparadas na sequencia: {disparos} "
          "(esperado: 1).")
    return 0 if disparos == 1 else 1


def _importar_cv2():
    try:
        import cv2
    except ImportError:
        print("Falta o OpenCV neste PC. Instale uma vez com:\n"
              "    pip install opencv-python\n"
              "e rode o simulador de novo.")
        return None
    return cv2


def listar_cameras():
    cv2 = _importar_cv2()
    if cv2 is None:
        return 2
    achou = False
    for indice in range(5):
        captura = cv2.VideoCapture(indice)
        aberta = captura.isOpened()
        if aberta:
            ok, _quadro = captura.read()
            print(f"--camera {indice}: abre"
                  + (" e entrega imagem." if ok
                     else ", mas nao entregou imagem."))
            achou = True
        captura.release()
    if not achou:
        print("Nenhuma camera abriu. Confira o aplicativo de "
              "webcam do celular conectado ao PC (USB/Wi-Fi) e "
              "se outro programa nao esta usando a camera.")
    return 0


def rodar_camera(args):
    cv2 = _importar_cv2()
    if cv2 is None:
        return 2
    backend = cv2.CAP_DSHOW if sys.platform.startswith("win") \
        else cv2.CAP_ANY
    captura = cv2.VideoCapture(args.camera, backend)
    if not captura.isOpened():
        print(f"Camera {args.camera} nao abriu. Rode com "
              "--listar-cameras e tente outro indice; confira "
              "o aplicativo de webcam do celular conectado.")
        return 2
    classificador = cv2.CascadeClassifier(
        cv2.data.haarcascades
        + "haarcascade_frontalface_default.xml")
    if classificador.empty():
        print("Detector de rosto do OpenCV nao carregou; "
              "reinstale com: pip install --force-reinstall "
              "opencv-python")
        captura.release()
        return 2
    leitor_qr = cv2.QRCodeDetector() if args.qr else None
    zona = Zona()
    maquina = MaquinaPassagem(
        quadros_confirmacao=args.quadros,
        cooldown_seg=args.cooldown)
    ultimo_texto = "Passe pela area demarcada."
    ultima_cor = (0, 215, 255)  # amarelo (BGR)
    print("Camera aberta. Passe pela area demarcada; "
          "Q sai, R rearma.")
    try:
        while True:
            ok, quadro = captura.read()
            if not ok:
                print("A camera parou de entregar imagem.")
                return 2
            altura, largura = quadro.shape[:2]
            cinza = cv2.cvtColor(quadro, cv2.COLOR_BGR2GRAY)
            rostos = classificador.detectMultiScale(
                cinza, scaleFactor=1.1, minNeighbors=5,
                minSize=(60, 60))
            identificador = args.identificador
            presente = False
            for caixa in rostos:
                x, y, w, h = [int(v) for v in caixa]
                na_zona = zona.contem_centro(
                    (x, y, w, h), largura, altura)
                presente = presente or na_zona
                cv2.rectangle(
                    quadro, (x, y), (x + w, y + h),
                    (0, 215, 255) if na_zona else (120, 120, 120),
                    2)
            if leitor_qr is not None:
                texto_qr, pontos, _ = leitor_qr.detectAndDecode(
                    quadro)
                if texto_qr:
                    identificador = texto_qr.strip()
                    presente = True
                    cv2.putText(
                        quadro, "QR lido", (20, altura - 20),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                        (0, 215, 255), 2)
            if maquina.observar(presente):
                if identificador:
                    resultado = registrar_passagem(
                        args.servidor, args.chave, identificador,
                        direcao=args.direcao, dry_run=args.dry_run)
                    _mostrar_resultado(resultado)
                    nome = resultado.get("nome") or ""
                    ultimo_texto = (
                        ("Liberado: " if resultado.get("liberado")
                         else "Bloqueado: ")
                        + (nome + " -- " if nome else "")
                        + str(resultado.get("motivo", "")))[:90]
                    ultima_cor = ((80, 200, 80)
                                  if resultado.get("liberado")
                                  else (60, 60, 220))
                else:
                    ultimo_texto = ("Presenca detectada, sem QR "
                                    "para identificar.")
                    ultima_cor = (60, 60, 220)
                    print(ultimo_texto)
            x1, y1, x2, y2 = zona.retangulo(largura, altura)
            cv2.rectangle(quadro, (x1, y1), (x2, y2),
                          (0, 215, 255), 2)
            cv2.putText(quadro, "AREA DEMARCADA", (x1, y1 - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                        (0, 215, 255), 2)
            cv2.putText(quadro, ultimo_texto, (20, 32),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                        ultima_cor, 2)
            cv2.imshow("WayGym - camera de recepcao (simulacao)",
                       quadro)
            tecla = cv2.waitKey(1) & 0xFF
            if tecla in (ord("q"), ord("Q")):
                break
            if tecla in (ord("r"), ord("R")):
                maquina.rearmar()
                ultimo_texto = "Area rearmada. Passe de novo."
    finally:
        captura.release()
        cv2.destroyAllWindows()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--servidor",
                        default="http://127.0.0.1:8000",
                        help="endereco do WayGym")
    parser.add_argument("--chave", default="",
                        help="chave do conector da tela Acesso")
    parser.add_argument("--identificador", default="",
                        help="codigo, CPF ou e-mail do aluno "
                             "de teste")
    parser.add_argument("--qr", action="store_true",
                        help="identificar pelo QR lido na camera")
    parser.add_argument("--camera", type=int, default=0,
                        help="indice da webcam (celular = "
                             "geralmente 1 ou 2)")
    parser.add_argument("--listar-cameras", action="store_true")
    parser.add_argument("--direcao", default="entrada",
                        choices=["entrada", "saida"])
    parser.add_argument("--quadros", type=int, default=5,
                        help="quadros seguidos na area para "
                             "confirmar a passagem")
    parser.add_argument("--cooldown", type=int, default=60,
                        help="segundos anti-duplicidade")
    parser.add_argument("--teste-sem-camera",
                        action="store_true",
                        help="sequencia sintetica, sem webcam")
    parser.add_argument("--dry-run", action="store_true",
                        help="mostra o que enviaria, sem enviar")
    args = parser.parse_args(argv)
    if args.listar_cameras:
        return listar_cameras()
    if not args.qr and not args.identificador:
        parser.error("informe --identificador CODIGO do aluno "
                     "de teste ou use --qr")
    if not args.dry_run and not args.chave:
        parser.error("informe --chave wg_... da tela Acesso "
                     "(ou --dry-run para so ver o payload)")
    if args.teste_sem_camera:
        return teste_sem_camera(args)
    return rodar_camera(args)


if __name__ == "__main__":
    raise SystemExit(main())
