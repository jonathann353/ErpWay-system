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

Dois modos, rotulados na janela e no terminal:
- MODO PRESENCA (padrao): a camera detecta um rosto na area e a
  identificacao vem do codigo (``--identificador``) ou do QR
  (``--qr``). Qualquer rosto dispara o codigo informado -- prova
  o caminho, NAO e controle de acesso.
- MODO FACIAL (``--facial``): reconhecimento real. Cadastro
  local com consentimento explicito (``--cadastrar-rosto``),
  assinatura SFace comparada 1:N com limite de confianca e
  margem; desconhecido bloqueia sem chamar a API e sem marcar
  presenca. Nenhuma imagem sai do PC; assinaturas ficam em
  ~/.waygym-facial/rostos.json, fora do repositorio.

Uso (teste de conexao, sem camera):
    python docs/simulador-camera-recepcao.py --teste-sem-camera \
        --servidor http://127.0.0.1:8000 --chave wg_... \
        --identificador CODIGO_DO_ALUNO

Uso (facial real):
    pip install "opencv-python<5"
    python docs/simulador-camera-recepcao.py --cadastrar-rosto \
        --camera 0 --identificador CODIGO_DO_ALUNO
    python docs/simulador-camera-recepcao.py --facial --camera 0 \
        --servidor http://127.0.0.1:8000 --chave wg_...

Uso (celular como webcam, modo presenca):
    pip install "opencv-python<5"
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
    print("MODO PRESENCA (codigo/QR, nao e facial): qualquer "
          "rosto dispara o codigo informado. Camera aberta; "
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



# ------------------------------------------------------------------
# Reconhecimento facial real (modo --facial)
#
# Diferente do modo presenca (codigo/QR), aqui quem identifica e o
# rosto: cadastro local com consentimento explicito, assinatura
# (embedding) gerada pelo modelo SFace do OpenCV Zoo, comparacao
# 1:N com limite de confianca e margem sobre o segundo colocado.
# Rosto desconhecido ou ambiguo NAO chama a API de acesso e nao
# marca presenca de ninguem. Identificado, chama a mesma API com
# o codigo daquele aluno; quem decide liberar continua o WayGym.
#
# Modelos gratuitos (OpenCV Zoo, licenca Apache-2.0), baixados uma
# vez para fora do repositorio e conferidos por SHA-256:
#   YuNet  (deteccao)  face_detection_yunet_2023mar.onnx
#   SFace  (assinatura) face_recognition_sface_2021dec.onnx
# Requer opencv-python<5 (a versao 5 removeu APIs usadas aqui).
# ------------------------------------------------------------------

import hashlib
import math
import os
from datetime import datetime, timezone
from pathlib import Path

LIMIAR_FACIAL_PADRAO = 0.40   # cosseno SFace; referencia OpenCV: 0.363
MARGEM_FACIAL_PADRAO = 0.08   # folga minima sobre o 2o colocado
FRASE_CONSENTIMENTO = "AUTORIZO"

MODELOS_FACIAIS = {
    "face_detection_yunet_2023mar.onnx": (
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804"
        "ed2552fa4"),
    "face_recognition_sface_2021dec.onnx": (
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e834840"
        "87c34e79"),
}


def pasta_facial():
    """Pasta local fora do repo: assinaturas e modelos."""
    return Path.home() / ".waygym-facial"


def arquivo_rostos_padrao():
    return pasta_facial() / "rostos.json"


def _normalizar(vetor):
    norma = math.sqrt(sum(float(v) * float(v) for v in vetor))
    if norma == 0:
        return None
    return [float(v) / norma for v in vetor]


def cosseno(a, b):
    na, nb = _normalizar(a), _normalizar(b)
    if na is None or nb is None or len(na) != len(nb):
        return -1.0
    return sum(x * y for x, y in zip(na, nb))


def _centroide(amostras):
    validas = [_normalizar(a) for a in amostras]
    validas = [a for a in validas if a]
    if not validas:
        return None
    soma = [sum(a[i] for a in validas) for i in range(len(validas[0]))]
    return _normalizar(soma)


def identificar_rosto(embedding, cadastros,
                      limiar=LIMIAR_FACIAL_PADRAO,
                      margem=MARGEM_FACIAL_PADRAO):
    """1:N: so identifica com confianca e folga sobre o 2o.

    Devolve dict com identificado/codigo/confianca/segundo/motivo.
    Desconhecido e ambiguo voltam identificado=False -- quem chama
    nao pode liberar nem marcar presenca nesse caso.
    """
    pontuacoes = []
    for codigo, cadastro in (cadastros or {}).items():
        centro = _centroide(cadastro.get("amostras") or [])
        if centro is None:
            continue
        pontuacoes.append((cosseno(embedding, centro), str(codigo)))
    if not pontuacoes:
        return {"identificado": False, "codigo": None,
                "confianca": 0.0, "segundo": 0.0,
                "motivo": "Nenhum rosto cadastrado neste PC."}
    pontuacoes.sort(reverse=True)
    melhor, codigo = pontuacoes[0]
    segundo = pontuacoes[1][0] if len(pontuacoes) > 1 else -1.0
    if melhor < limiar:
        return {"identificado": False, "codigo": None,
                "confianca": melhor, "segundo": segundo,
                "motivo": "Rosto nao reconhecido (confianca "
                          f"{melhor:.2f} abaixo de {limiar:.2f})."}
    if melhor - segundo < margem:
        return {"identificado": False, "codigo": None,
                "confianca": melhor, "segundo": segundo,
                "motivo": "Rosto ambiguo entre dois cadastros "
                          f"({melhor:.2f} x {segundo:.2f}); "
                          "confirmar na recepcao."}
    return {"identificado": True, "codigo": codigo,
            "confianca": melhor, "segundo": segundo,
            "motivo": f"Rosto reconhecido (confianca {melhor:.2f})."}


def carregar_cadastros(caminho):
    caminho = Path(caminho)
    if not caminho.exists():
        return {}
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    return dados if isinstance(dados, dict) else {}


def salvar_cadastros(caminho, cadastros):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(
        json.dumps(cadastros, ensure_ascii=False), encoding="utf-8")
    os.replace(temporario, caminho)
    try:
        os.chmod(caminho, 0o600)
    except OSError:
        pass  # Windows: permissao do perfil do usuario


def registrar_cadastro(cadastros, codigo, amostras, consentiu,
                       agora=None):
    """Cadastro so com consentimento explicito e amostras reais."""
    if not consentiu:
        raise ValueError(
            "Cadastro recusado: sem consentimento explicito do "
            "aluno nao se guarda assinatura de rosto (LGPD).")
    codigo = str(codigo or "").strip()
    if not codigo:
        raise ValueError("Informe o codigo do aluno do cadastro.")
    validas = [_normalizar(a) for a in amostras]
    validas = [a for a in validas if a]
    if len(validas) < 3:
        raise ValueError(
            "Amostras insuficientes: capture pelo menos 3 "
            "assinaturas boas do rosto.")
    agora = agora or datetime.now(timezone.utc).isoformat()
    cadastros[codigo] = {
        "amostras": validas,
        "consentimento_em": agora,
        "atualizado_em": agora,
    }
    return cadastros[codigo]


def excluir_cadastro(cadastros, codigo):
    return cadastros.pop(str(codigo), None) is not None


class ProvaVidaMovimento:
    """Prova de vida basica: exige movimento real do rosto.

    Foto parada na frente da camera nao passa: o centro do rosto
    precisa se deslocar ou o rosto precisa crescer/encolher
    (aproximar/afastar) durante a confirmacao. Limite honesto:
    nao e anti-spoof certificado -- foto movimentada a mao pode
    enganar; terminal facial de mercado tem prova de vida propria.
    """

    def __init__(self, deslocamento_min=0.05, escala_min=0.10):
        self.deslocamento_min = deslocamento_min
        self.escala_min = escala_min
        self.reiniciar()

    def reiniciar(self):
        self._centros = []
        self._larguras = []

    def observar(self, centro_x_rel, largura_rel):
        self._centros.append(float(centro_x_rel))
        self._larguras.append(float(largura_rel))
        if len(self._centros) < 3:
            return False
        deslocou = (max(self._centros) - min(self._centros)
                    >= self.deslocamento_min)
        menor, maior = min(self._larguras), max(self._larguras)
        escalou = menor > 0 and (maior - menor) / menor >= self.escala_min
        return deslocou or escalou


def processar_rosto(embedding, cadastros, servidor, chave,
                    direcao="entrada", dry_run=False,
                    limiar=LIMIAR_FACIAL_PADRAO,
                    margem=MARGEM_FACIAL_PADRAO, chamar=None):
    """Identifica e, so se identificado, pergunta ao WayGym.

    Desconhecido/ambiguo: bloqueia aqui, sem chamar a API e sem
    marcar presenca de ninguem.
    """
    quem = identificar_rosto(embedding, cadastros, limiar, margem)
    if not quem["identificado"]:
        return {"liberado": False, "identificado": False,
                "codigo": None, "confianca": quem["confianca"],
                "motivo": quem["motivo"] + " Nada foi marcado."}
    chamar = chamar or registrar_passagem
    resultado = chamar(servidor, chave, quem["codigo"],
                       direcao=direcao, dry_run=dry_run)
    resultado["identificado"] = True
    resultado["codigo"] = quem["codigo"]
    resultado["confianca"] = quem["confianca"]
    return resultado


def _sha256(caminho):
    resumo = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            resumo.update(bloco)
    return resumo.hexdigest()


def garantir_modelos(pasta=None, baixar=None):
    """Baixa YuNet+SFace uma vez, conferindo SHA-256.

    Modelo com hash divergente e apagado e recusado -- nunca roda
    modelo trocado. Devolve {nome: caminho}.
    """
    pasta = Path(pasta) if pasta else pasta_facial() / "modelos"
    pasta.mkdir(parents=True, exist_ok=True)
    baixar = baixar or (lambda url, destino:
                        urllib.request.urlretrieve(url, destino))
    caminhos = {}
    for nome, (url, esperado) in MODELOS_FACIAIS.items():
        destino = pasta / nome
        if not destino.exists() or _sha256(destino) != esperado:
            print(f"Baixando modelo {nome} (uma vez so)...")
            baixar(url, str(destino))
            if _sha256(destino) != esperado:
                destino.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Modelo {nome} com SHA-256 divergente; "
                    "apagado e recusado. Confira a conexao e "
                    "tente de novo.")
        caminhos[nome] = str(destino)
    return caminhos


class MotorFacial:
    """YuNet detecta, SFace assina. Roda local, nada sai do PC."""

    def __init__(self, cv2, modelos):
        if not hasattr(cv2, "FaceRecognizerSF_create"):
            raise RuntimeError(
                "OpenCV sem reconhecimento facial: instale "
                'pip install "opencv-python<5"')
        self.cv2 = cv2
        self.detector = cv2.FaceDetectorYN_create(
            modelos["face_detection_yunet_2023mar.onnx"], "",
            (320, 320), 0.9, 0.3, 5000)
        self.reconhecedor = cv2.FaceRecognizerSF_create(
            modelos["face_recognition_sface_2021dec.onnx"], "")

    def rostos(self, quadro):
        """[(caixa x,y,w,h, confianca, embedding)] do maior p/ menor."""
        altura, largura = quadro.shape[:2]
        self.detector.setInputSize((largura, altura))
        _, faces = self.detector.detect(quadro)
        achados = []
        if faces is None:
            return achados
        for face in faces:
            x, y, w, h = [int(v) for v in face[:4]]
            alinhado = self.reconhecedor.alignCrop(quadro, face)
            vetor = self.reconhecedor.feature(alinhado).flatten()
            achados.append(((x, y, w, h), float(face[-1]),
                            [float(v) for v in vetor]))
        achados.sort(key=lambda item: item[0][2] * item[0][3],
                     reverse=True)
        return achados


def _abrir_camera(cv2, indice):
    backend = cv2.CAP_DSHOW if sys.platform.startswith("win") \
        else cv2.CAP_ANY
    captura = cv2.VideoCapture(indice, backend)
    if not captura.isOpened():
        print(f"Camera {indice} nao abriu. Rode com "
              "--listar-cameras e tente outro indice.")
        return None
    return captura


def cadastrar_rosto(args):
    """Enrollment local: consentimento digitado + varias amostras."""
    cv2 = _importar_cv2()
    if cv2 is None:
        return 2
    print("Cadastro de rosto para controle de acesso.")
    print("A assinatura do rosto fica so neste PC, fora do "
          "repositorio, e pode ser excluida com --excluir-rosto.")
    print("Quem nao autorizar entra por QR, CPF ou catraca.")
    resposta = input(
        f"Aluno {args.identificador} autoriza? Digite "
        f"{FRASE_CONSENTIMENTO} para continuar: ").strip()
    if resposta != FRASE_CONSENTIMENTO:
        print("Sem consentimento explicito, nada foi cadastrado.")
        return 2
    motor = MotorFacial(cv2, garantir_modelos())
    captura = _abrir_camera(cv2, args.camera)
    if captura is None:
        return 2
    amostras, quadros = [], 0
    print(f"Olhe para a camera e mova o rosto devagar "
          f"(frente, leve esquerda/direita). Capturando "
          f"{args.amostras} amostras; Q cancela.")
    try:
        while len(amostras) < args.amostras:
            ok, quadro = captura.read()
            if not ok:
                print("A camera parou de entregar imagem.")
                return 2
            quadros += 1
            altura, largura = quadro.shape[:2]
            achados = motor.rostos(quadro)
            texto = f"Amostras: {len(amostras)}/{args.amostras}"
            if achados:
                (x, y, w, h), confianca, vetor = achados[0]
                cv2.rectangle(quadro, (x, y), (x + w, y + h),
                              (0, 215, 255), 2)
                # Amostra boa: rosto grande, deteccao firme e
                # espacada no tempo para variar o angulo.
                if w >= 90 and confianca >= 0.9 and quadros % 12 == 0:
                    amostras.append(vetor)
                    texto += "  capturada"
            else:
                texto += "  nenhum rosto detectado"
            cv2.putText(quadro, texto, (20, 32),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                        (0, 215, 255), 2)
            cv2.imshow("WayGym - cadastro de rosto", quadro)
            if cv2.waitKey(1) & 0xFF in (ord("q"), ord("Q")):
                print("Cadastro cancelado; nada foi salvo.")
                return 2
    finally:
        captura.release()
        cv2.destroyAllWindows()
    cadastros = carregar_cadastros(args.arquivo_rostos)
    registrar_cadastro(cadastros, args.identificador, amostras,
                       consentiu=True)
    salvar_cadastros(args.arquivo_rostos, cadastros)
    print(f"Rosto do aluno {args.identificador} cadastrado com "
          f"{len(amostras)} amostras em {args.arquivo_rostos}")
    return 0


def rodar_camera_facial(args):
    """Modo facial: qualquer rosto NAO libera; so o reconhecido."""
    cv2 = _importar_cv2()
    if cv2 is None:
        return 2
    cadastros = carregar_cadastros(args.arquivo_rostos)
    if not cadastros:
        print("Nenhum rosto cadastrado. Cadastre antes com "
              "--cadastrar-rosto --identificador CODIGO.")
        return 2
    motor = MotorFacial(cv2, garantir_modelos())
    captura = _abrir_camera(cv2, args.camera)
    if captura is None:
        return 2
    zona = Zona()
    prova_vida = ProvaVidaMovimento()
    ultimo_texto = "MODO FACIAL: passe pela area demarcada."
    ultima_cor = (0, 215, 255)
    candidato, seguidos = None, 0
    aguardando_sair = False
    fora_seguidos = 0
    ultimos_disparos = {}
    print("MODO FACIAL (reconhecimento real). Desconhecido "
          "bloqueia sem marcar presenca. Q sai, R rearma.")
    try:
        while True:
            ok, quadro = captura.read()
            if not ok:
                print("A camera parou de entregar imagem.")
                return 2
            altura, largura = quadro.shape[:2]
            achados = motor.rostos(quadro)
            na_zona = [a for a in achados
                       if zona.contem_centro(a[0], largura, altura)]
            if not na_zona:
                candidato, seguidos = None, 0
                prova_vida.reiniciar()
                fora_seguidos += 1
                if fora_seguidos >= 10:
                    aguardando_sair = False
            else:
                fora_seguidos = 0
                (x, y, w, h), _, vetor = na_zona[0]
                cv2.rectangle(quadro, (x, y), (x + w, y + h),
                              (0, 215, 255), 2)
                vivo = prova_vida.observar(
                    (x + w / 2) / largura, w / largura)
                quem = identificar_rosto(
                    vetor, cadastros, args.limiar, args.margem)
                chave_candidato = quem["codigo"] or "desconhecido"
                if chave_candidato == candidato:
                    seguidos += 1
                else:
                    candidato, seguidos = chave_candidato, 1
                if not aguardando_sair and seguidos >= 3 and vivo:
                    agora = time.monotonic()
                    ultimo = ultimos_disparos.get(chave_candidato)
                    if ultimo is None or agora - ultimo >= args.cooldown:
                        ultimos_disparos[chave_candidato] = agora
                        resultado = processar_rosto(
                            vetor, cadastros, args.servidor,
                            args.chave, direcao=args.direcao,
                            dry_run=args.dry_run,
                            limiar=args.limiar, margem=args.margem)
                        _mostrar_resultado(resultado)
                        nome = resultado.get("nome") or (
                            "aluno " + str(resultado["codigo"])
                            if resultado.get("identificado")
                            else "desconhecido")
                        ultimo_texto = (
                            ("Liberado: " if resultado.get("liberado")
                             else "Bloqueado: ") + nome + " -- "
                            + str(resultado.get("motivo", "")))[:90]
                        ultima_cor = ((80, 200, 80)
                                      if resultado.get("liberado")
                                      else (60, 60, 220))
                    aguardando_sair = True
                    prova_vida.reiniciar()
                elif not vivo and not aguardando_sair:
                    ultimo_texto = ("Mova o rosto ou aproxime-se "
                                    "(prova de vida).")
                    ultima_cor = (0, 215, 255)
            x1, y1, x2, y2 = zona.retangulo(largura, altura)
            cv2.rectangle(quadro, (x1, y1), (x2, y2),
                          (0, 215, 255), 2)
            cv2.putText(quadro, "AREA DEMARCADA", (x1, y1 - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                        (0, 215, 255), 2)
            cv2.putText(quadro, ultimo_texto, (20, 32),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                        ultima_cor, 2)
            cv2.imshow("WayGym - camera facial (simulacao)", quadro)
            tecla = cv2.waitKey(1) & 0xFF
            if tecla in (ord("q"), ord("Q")):
                break
            if tecla in (ord("r"), ord("R")):
                aguardando_sair = False
                ultimos_disparos.clear()
                prova_vida.reiniciar()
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
    parser.add_argument("--facial", action="store_true",
                        help="reconhecimento facial real: so o "
                             "rosto cadastrado e reconhecido "
                             "dispara; desconhecido bloqueia "
                             "sem marcar presenca")
    parser.add_argument("--cadastrar-rosto", action="store_true",
                        help="cadastra o rosto do --identificador "
                             "neste PC, com consentimento "
                             "explicito digitado")
    parser.add_argument("--excluir-rosto", default="",
                        help="exclui a assinatura do codigo "
                             "informado e sai")
    parser.add_argument("--listar-rostos", action="store_true",
                        help="lista codigos cadastrados (sem "
                             "mostrar assinaturas) e sai")
    parser.add_argument("--baixar-modelos", action="store_true",
                        help="baixa e confere os modelos "
                             "YuNet/SFace e sai")
    parser.add_argument("--arquivo-rostos",
                        default=str(arquivo_rostos_padrao()),
                        help="arquivo local das assinaturas "
                             "(padrao fora do repositorio)")
    parser.add_argument("--limiar", type=float,
                        default=LIMIAR_FACIAL_PADRAO,
                        help="confianca minima do match facial")
    parser.add_argument("--margem", type=float,
                        default=MARGEM_FACIAL_PADRAO,
                        help="folga minima sobre o 2o colocado")
    parser.add_argument("--amostras", type=int, default=8,
                        help="amostras no cadastro do rosto")
    parser.add_argument("--dry-run", action="store_true",
                        help="mostra o que enviaria, sem enviar")
    args = parser.parse_args(argv)
    if args.listar_cameras:
        return listar_cameras()
    if args.baixar_modelos:
        for nome, caminho in garantir_modelos().items():
            print(f"{nome}: {caminho} (SHA-256 conferido)")
        return 0
    if args.listar_rostos:
        cadastros = carregar_cadastros(args.arquivo_rostos)
        if not cadastros:
            print("Nenhum rosto cadastrado neste PC.")
        for codigo, cadastro in sorted(cadastros.items()):
            print(f"aluno {codigo}: "
                  f"{len(cadastro.get('amostras') or [])} amostras, "
                  f"consentimento em "
                  f"{cadastro.get('consentimento_em', '?')}")
        return 0
    if args.excluir_rosto:
        cadastros = carregar_cadastros(args.arquivo_rostos)
        if excluir_cadastro(cadastros, args.excluir_rosto):
            salvar_cadastros(args.arquivo_rostos, cadastros)
            print(f"Assinatura do aluno {args.excluir_rosto} "
                  "excluida deste PC.")
            return 0
        print(f"Aluno {args.excluir_rosto} nao estava cadastrado.")
        return 2
    if args.cadastrar_rosto:
        if not args.identificador:
            parser.error("informe --identificador CODIGO do aluno "
                         "que vai cadastrar o rosto")
        return cadastrar_rosto(args)
    if args.facial:
        if not args.dry_run and not args.chave:
            parser.error("informe --chave wg_... da tela Acesso "
                         "(ou --dry-run para so identificar)")
        return rodar_camera_facial(args)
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
