"""Conexao autorizada OAuth do Mercado Pago (0021), mockado.

Botao -> autorizacao com state/PKCE -> callback confere sessao e
academia -> tokens cifrados -> refresh automatico -> desconectar
apaga tokens. Nenhum token aparece no resumo da tela.
"""

import time
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from aluno.dominios.core.servicos import ErroDominio
from aluno.dominios.pagamentos import gateway, oauth_mp, views_gateway
from aluno.models_plataforma import Academia, GatewayAcademia

OAUTH_SETTINGS = dict(
    MERCADO_PAGO_OAUTH_CLIENT_ID="app-waygym",
    MERCADO_PAGO_OAUTH_CLIENT_SECRET="segredo-app",
    MERCADO_PAGO_OAUTH_REDIRECT_URI=(
        "https://waygym.test/financeiro/mercadopago/callback/"),
    MERCADO_PAGO_OAUTH_AUTH_URL=(
        "https://auth.mercadopago.com/authorization"),
    MERCADO_PAGO_OAUTH_PKCE=True,
    MERCADO_PAGO_OAUTH_TEST_TOKEN=False,
)


class RespostaFake:
    def __init__(self, status_code, corpo):
        self.status_code = status_code
        self._corpo = corpo

    def json(self):
        return self._corpo


@override_settings(**OAUTH_SETTINGS)
class OAuthMercadoPagoTests(TestCase):
    def setUp(self):
        self.academia = Academia.objects.create(
            nome="Academia OAuth", slug="academia-oauth",
            email_responsavel="dono@teste.com",
            status=Academia.Status.ATIVA)

    def test_url_autorizacao_com_state_e_pkce(self):
        verifier, challenge = oauth_mp.gerar_pkce()
        url = oauth_mp.url_autorizacao("estado-1", challenge)
        parametros = parse_qs(urlparse(url).query)
        self.assertEqual(parametros["client_id"], ["app-waygym"])
        self.assertEqual(parametros["response_type"], ["code"])
        self.assertEqual(parametros["state"], ["estado-1"])
        self.assertEqual(parametros["code_challenge_method"], ["S256"])
        self.assertNotIn(verifier, url)
        self.assertNotIn("segredo-app", url)

    def test_sem_aplicacao_configurada_recusa_honesta(self):
        with override_settings(MERCADO_PAGO_OAUTH_CLIENT_ID=""):
            self.assertFalse(oauth_mp.oauth_disponivel())
            with self.assertRaises(ErroDominio):
                oauth_mp.url_autorizacao("estado")

    def test_troca_codigo_e_salva_tokens_cifrados(self):
        chamadas = []

        def transporte(url, json=None, timeout=None):
            chamadas.append((url, json))
            return RespostaFake(200, {
                "access_token": "APP_USR-academia",
                "refresh_token": "TG-refresh",
                "public_key": "APP_USR-public",
                "user_id": 12345,
                "scope": "offline_access read write",
                "expires_in": 15552000,
            })

        dados = oauth_mp.trocar_codigo(
            "codigo-1", "verifier-1", transporte=transporte)
        url, corpo = chamadas[0]
        self.assertEqual(url, "https://api.mercadopago.com/oauth/token")
        self.assertEqual(corpo["grant_type"], "authorization_code")
        self.assertEqual(corpo["code_verifier"], "verifier-1")

        config = oauth_mp.salvar_conexao(self.academia, dados)
        self.assertEqual(config.origem_conexao, "oauth")
        self.assertNotIn("APP_USR-academia",
                         config.access_token_cifrado)
        self.assertNotIn("TG-refresh",
                         config.oauth_refresh_token_cifrado)
        token, _segredo, origem = gateway.credenciais(self.academia.pk)
        self.assertEqual((token, origem), ("APP_USR-academia", "academia"))
        resumo = gateway.resumo_para_admin(self.academia.pk)
        self.assertTrue(resumo["oauth"]["conectado"])
        self.assertNotIn("APP_USR-academia", str(resumo))
        self.assertNotIn("TG-refresh", str(resumo))

    def test_refresh_automatico_rotaciona_tokens(self):
        oauth_mp.salvar_conexao(self.academia, {
            "access_token": "velho", "refresh_token": "refresh-velho",
            "expires_in": 60})
        GatewayAcademia.objects.filter(academia=self.academia).update(
            oauth_expira_em=timezone.now() + timedelta(days=1))

        def transporte(url, json=None, timeout=None):
            self.assertEqual(json["grant_type"], "refresh_token")
            self.assertEqual(json["refresh_token"], "refresh-velho")
            return RespostaFake(200, {
                "access_token": "novo", "refresh_token": "refresh-novo",
                "expires_in": 15552000})

        with mock.patch.object(oauth_mp.requests, "post", transporte):
            token, _s, origem = gateway.credenciais(self.academia.pk)
        self.assertEqual((token, origem), ("novo", "academia"))
        config = GatewayAcademia.objects.get(academia=self.academia)
        self.assertEqual(
            gateway._decifrar(config.oauth_refresh_token_cifrado),
            "refresh-novo")

    def test_desconectar_apaga_tokens(self):
        oauth_mp.salvar_conexao(self.academia, {
            "access_token": "tok", "refresh_token": "ref",
            "expires_in": 15552000})
        oauth_mp.desconectar(self.academia)
        config = GatewayAcademia.objects.get(academia=self.academia)
        self.assertEqual(config.access_token_cifrado, "")
        self.assertEqual(config.oauth_refresh_token_cifrado, "")
        self.assertEqual(config.oauth_status, "desconectado")
        self.assertFalse(gateway.conta_conectada(self.academia.pk))

    def test_callback_state_divergente_nao_conecta(self):
        fabrica = RequestFactory()
        pedido = fabrica.get(
            "/financeiro/mercadopago/callback/",
            {"code": "codigo", "state": "errado"})
        pedido.session = {
            "user_id": 9,
            "mp_oauth": {
                "state": "certo", "verifier": "v",
                "academia_id": self.academia.pk, "user_id": 9,
                "expira": int(time.time()) + 600}}
        pedido.academia_obj = self.academia
        pedido._messages = FallbackStorage(pedido)
        with mock.patch.object(views_gateway, "so_admin",
                               return_value=True), \
                mock.patch.object(oauth_mp, "trocar_codigo") as trocar:
            resposta = views_gateway.mercadopago_callback(pedido)
        self.assertEqual(resposta.status_code, 302)
        trocar.assert_not_called()
        self.assertFalse(GatewayAcademia.objects.filter(
            academia=self.academia).exists())

    def test_callback_valido_conecta_na_academia_da_sessao(self):
        fabrica = RequestFactory()
        pedido = fabrica.get(
            "/financeiro/mercadopago/callback/",
            {"code": "codigo", "state": "certo"})
        pedido.session = {
            "user_id": 9,
            "mp_oauth": {
                "state": "certo", "verifier": "v",
                "academia_id": self.academia.pk, "user_id": 9,
                "expira": int(time.time()) + 600}}
        pedido.academia_obj = self.academia
        pedido._messages = FallbackStorage(pedido)
        with mock.patch.object(views_gateway, "so_admin",
                               return_value=True), \
                mock.patch.object(
                    oauth_mp, "trocar_codigo",
                    return_value={"access_token": "tok",
                                  "refresh_token": "ref",
                                  "expires_in": 15552000}):
            resposta = views_gateway.mercadopago_callback(pedido)
        self.assertEqual(resposta.status_code, 302)
        config = GatewayAcademia.objects.get(academia=self.academia)
        self.assertEqual(config.origem_conexao, "oauth")
