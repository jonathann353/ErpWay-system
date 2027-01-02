"""Simulador da camera de recepcao: area, passagem e API.

O script roda no PC da recepcao (celular como webcam); aqui
provamos a logica pura dele: area demarcada, confirmacao da
passagem uma unica vez com anti-duplicidade, payload para a
API de acesso das catracas e recusa honesta sem conexao.
Reconhecimento facial nao entra: a camera detecta presenca e
a identificacao vem do codigo/QR, sem imagem saindo do PC.
"""

import importlib.util
import io
import json
import urllib.error
from pathlib import Path

from django.test import SimpleTestCase

BASE = Path(__file__).resolve().parent.parent


def _carregar_simulador():
    caminho = BASE / "docs" / "simulador-camera-recepcao.py"
    spec = importlib.util.spec_from_file_location(
        "simulador_camera_recepcao", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


sim = _carregar_simulador()


class ZonaTests(SimpleTestCase):
    def test_centro_dentro_e_fora_da_area(self):
        zona = sim.Zona()
        # Rosto no centro do quadro: dentro da area demarcada.
        self.assertTrue(zona.contem_centro(
            (450, 300, 100, 100), 1000, 800))
        # Rosto no canto: fora.
        self.assertFalse(zona.contem_centro(
            (0, 0, 80, 80), 1000, 800))
        self.assertEqual(
            zona.retangulo(1000, 800), (300, 120, 700, 720))


class MaquinaPassagemTests(SimpleTestCase):
    def test_confirma_uma_vez_e_exige_sair_da_area(self):
        maquina = sim.MaquinaPassagem(
            quadros_confirmacao=5, quadros_saida=10,
            cooldown_seg=60)
        disparos = [
            maquina.observar(True, agora=indice * 0.1)
            for indice in range(40)]
        self.assertEqual(sum(disparos), 1)
        # Sai da area, volta depois do cooldown: marca de novo.
        for indice in range(15):
            maquina.observar(False, agora=10 + indice * 0.1)
        disparos = [
            maquina.observar(True, agora=70 + indice * 0.1)
            for indice in range(10)]
        self.assertEqual(sum(disparos), 1)

    def test_cooldown_barra_volta_rapida_sem_disparar_depois(self):
        maquina = sim.MaquinaPassagem(
            quadros_confirmacao=3, quadros_saida=5,
            cooldown_seg=60)
        for indice in range(3):
            ultimo = maquina.observar(True, agora=indice * 0.1)
        self.assertTrue(ultimo)
        for indice in range(10):
            maquina.observar(False, agora=1 + indice * 0.1)
        # Volta dentro do cooldown e fica parada: nunca dispara,
        # nem quando o cooldown vence com ela ainda na area.
        disparos = [
            maquina.observar(True, agora=2 + indice)
            for indice in range(90)]
        self.assertEqual(sum(disparos), 0)

    def test_presenca_curta_nao_confirma(self):
        maquina = sim.MaquinaPassagem(quadros_confirmacao=5)
        disparos = [maquina.observar(True, agora=0),
                    maquina.observar(True, agora=0.1),
                    maquina.observar(False, agora=0.2),
                    maquina.observar(True, agora=0.3)]
        self.assertEqual(sum(disparos), 0)


class ApiSimuladorTests(SimpleTestCase):
    def test_payload_metodo_camera_recepcao(self):
        payload = sim.montar_payload(" 123 ")
        self.assertEqual(payload, {
            "identificador": "123", "direcao": "entrada",
            "metodo": "camera_recepcao"})
        self.assertEqual(
            sim.montar_payload("123", "saida")["direcao"],
            "saida")
        self.assertEqual(
            sim.montar_payload("123", "outra")["direcao"],
            "entrada")

    def test_decidir_chama_api_de_acesso_com_a_chave(self):
        pedidos = []

        def abrir(pedido, timeout=None):
            pedidos.append(pedido)
            corpo = json.dumps({
                "liberado": True, "nome": "Maria Silva",
                "motivo": "Acesso liberado."}).encode("utf-8")
            return io.BytesIO(corpo)

        resultado = sim.registrar_passagem(
            "http://127.0.0.1:8000/", "wg_chave", "123",
            abrir=abrir)
        self.assertTrue(resultado["liberado"])
        self.assertEqual(len(pedidos), 1)
        pedido = pedidos[0]
        self.assertEqual(
            pedido.full_url,
            "http://127.0.0.1:8000/api/acesso/v1/decidir/")
        self.assertEqual(
            pedido.get_header("Authorization"), "Bearer wg_chave")
        enviado = json.loads(pedido.data.decode("utf-8"))
        self.assertEqual(enviado["metodo"], "camera_recepcao")

    def test_sem_conexao_nao_finge_liberacao(self):
        def abrir(pedido, timeout=None):
            raise urllib.error.URLError("sem rede")

        resultado = sim.registrar_passagem(
            "http://127.0.0.1:8000", "wg_chave", "123",
            abrir=abrir)
        self.assertFalse(resultado["liberado"])
        self.assertIn("Sem conexao", resultado["motivo"])

    def test_resposta_html_nao_vira_sem_conexao(self):
        # Servidor antigo redirecionando para o login devolve
        # HTML: o motivo tem que dizer isso, nao mandar
        # conferir servidor que esta no ar.
        def abrir(pedido, timeout=None):
            return io.BytesIO(b"<html>login</html>")

        resultado = sim.registrar_passagem(
            "http://127.0.0.1:8000", "wg_chave", "123",
            abrir=abrir)
        self.assertFalse(resultado["liberado"])
        self.assertIn("sem JSON", resultado["motivo"])
        self.assertNotIn("Sem conexao", resultado["motivo"])

    def test_dry_run_nao_envia(self):
        resultado = sim.registrar_passagem(
            "http://127.0.0.1:8000", "", "123", dry_run=True)
        self.assertTrue(resultado["simulado"])
        self.assertEqual(
            resultado["payload"]["metodo"], "camera_recepcao")

    def test_teste_sem_camera_dispara_uma_vez(self):
        class Args:
            quadros = 5
            cooldown = 60
            servidor = "http://127.0.0.1:8000"
            chave = ""
            identificador = "123"
            direcao = "entrada"
            dry_run = True

        self.assertEqual(sim.teste_sem_camera(Args()), 0)


class ContratoSimuladorTests(SimpleTestCase):
    def test_roteiro_e_limite_honesto(self):
        roteiro = (BASE / "docs" / "camera-recepcao-simulacao.md"
                   ).read_text(encoding="utf-8")
        self.assertIn("celular como webcam", roteiro)
        self.assertIn("--listar-cameras", roteiro)
        self.assertIn("0025_acesso_catracas", roteiro)
        self.assertIn("não é reconhecimento facial", roteiro)
        script = (BASE / "docs" / "simulador-camera-recepcao.py"
                  ).read_text(encoding="utf-8")
        self.assertIn("/api/acesso/v1/decidir/", script)
        self.assertIn("camera_recepcao", script)
        # Nenhuma imagem sai do PC: o script nao envia quadro
        # nem salva arquivo de imagem.
        self.assertNotIn("imwrite", script)
        self.assertNotIn("base64", script)
