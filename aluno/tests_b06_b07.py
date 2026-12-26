"""Testes B06+B07: Pix idempotente, producao e 2FA do dono.

Mocks/SQLite apenas: provedor falso com estado, nenhum Pix,
e-mail ou banco real. A tabela de dois fatores e criada no
SQLite efemero como as tabelas espelho das outras suites.
"""

import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aluno import views

from .dominios.contas import autenticacao

from .dominios.plataforma import dois_fatores
from aluno.dominios.pagamentos import servicos as pagamentos_servicos
from aluno.dominios.core import base
from .dominios.pagamentos import pix as pix_mod
from aluno.models_plataforma import (
    AuditoriaPlataforma,
    DoisFatoresDono,
)

from .tests_b01 import DuasAcademiasBase

DONO = override_settings(PLATFORM_OWNER_USERNAMES=("jonathan-dono",))
CPF_VALIDO = "529.982.247-25"


class FakeQueryComEstado:
    """Supabase falso que guarda linhas e aplica eq/in_ de verdade."""

    def __init__(self, linhas):
        self.linhas = linhas
        self._filtros = []
        self._operacao = "select"
        self._payload = None
        self._limite = None

    def select(self, *args, **kwargs):
        return self

    def insert(self, payload):
        self._operacao = "insert"
        self._payload = dict(payload)
        return self

    def update(self, payload):
        self._operacao = "update"
        self._payload = dict(payload)
        return self

    def delete(self):
        self._operacao = "delete"
        return self

    def eq(self, coluna, valor):
        self._filtros.append(
            lambda linha: str(linha.get(coluna)) == str(valor))
        return self

    def is_(self, coluna, valor):
        self._filtros.append(
            lambda linha: linha.get(coluna) is None)
        return self

    def in_(self, coluna, valores):
        valores = {str(v) for v in valores}
        self._filtros.append(
            lambda linha: str(linha.get(coluna)) in valores)
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, quantidade):
        self._limite = quantidade
        return self

    def _filtradas(self):
        return [linha for linha in self.linhas
                if all(f(linha) for f in self._filtros)]

    def execute(self):
        if self._operacao == "insert":
            linha = dict(self._payload)
            linha.setdefault("criado_em", timezone.now().isoformat())
            self.linhas.append(linha)
            return SimpleNamespace(data=[dict(linha)])
        if self._operacao == "update":
            afetadas = self._filtradas()
            for linha in afetadas:
                linha.update(self._payload)
            return SimpleNamespace(
                data=[dict(linha) for linha in afetadas])
        if self._operacao == "delete":
            afetadas = self._filtradas()
            for linha in afetadas:
                self.linhas.remove(linha)
            return SimpleNamespace(data=[])
        linhas = [dict(linha) for linha in self._filtradas()]
        if self._limite is not None:
            linhas = linhas[:self._limite]
        return SimpleNamespace(data=linhas)


class FakeSupabaseComEstado:
    def __init__(self, pagamentos=None):
        self.tabelas = {"pagamentos": list(pagamentos or [])}

    def table(self, nome):
        return FakeQueryComEstado(
            self.tabelas.setdefault(nome, []))


def sdk_pix(status="pending", mp_id="mp-novo", referencia=None,
            valor=100.0):
    sdk = MagicMock()
    sdk.payment.return_value.create.return_value = {"response": {
        "id": mp_id,
        "status": status,
        "point_of_interaction": {"transaction_data": {
            "qr_code": "qr-teste", "qr_code_base64": ""}},
    }}
    sdk.payment.return_value.get.return_value = {"response": {
        "status": status,
        "external_reference": referencia,
        "transaction_amount": valor,
        "point_of_interaction": {"transaction_data": {
            "qr_code": "qr-teste", "qr_code_base64": ""}},
    }}
    sdk.payment.return_value.update.return_value = {
        "response": {"status": "cancelled"}}
    return sdk


class PixReferenciaTests(SimpleTestCase):
    def test_referencia_deterministica_e_interpretavel(self):
        ref = pix_mod.referencia(3, 7, "202612", 2, 100.0)
        self.assertEqual(ref, "erpway-v1-3-7-202612-2-10000")
        dados = pix_mod.interpretar_referencia(ref)
        self.assertEqual(dados["academia_id"], 3)
        self.assertEqual(dados["cod_aluno"], 7)
        self.assertEqual(dados["valor"], 100)
        ref2 = pix_mod.referencia(3, 7, "202612", 2, 100.0, geracao=1)
        self.assertTrue(ref2.endswith("-g1"))
        self.assertNotEqual(
            pix_mod.chave_idempotencia(ref),
            pix_mod.chave_idempotencia(ref2))
        self.assertEqual(
            pix_mod.chave_idempotencia(ref),
            pix_mod.chave_idempotencia(ref))
        self.assertIsNone(pix_mod.interpretar_referencia("outra"))
        self.assertIsNone(pix_mod.interpretar_referencia(None))

    def test_terminal_nao_regride(self):
        for terminal in ("approved", "cancelled", "expired",
                         "rejected"):
            origens = pix_mod.origens_permitidas(terminal)
            self.assertNotIn("approved", origens)
            self.assertNotIn("cancelled", origens)
        self.assertIn(
            "pending", pix_mod.origens_permitidas("approved"))
        self.assertIn(
            "intencao", pix_mod.origens_permitidas("approved"))


class PixFluxoBase(DuasAcademiasBase):
    def setUp(self):
        super().setUp()
        aluno = self.dados["a"]["aluno"]
        self.cod_aluno = aluno.cod_aluno
        self.usuario_aluno = get_user_model().objects.create_user(
            "aluno-pix", password="senha-aluno-teste")
        aluno.id_auth = self.usuario_aluno.pk
        aluno.save(update_fields=["id_auth"])
        self.client_aluno = Client()
        session = self.client_aluno.session
        session["user_id"] = self.usuario_aluno.pk
        session["username"] = self.usuario_aluno.username
        session["papel"] = "aluno"
        session["cod_aluno"] = self.cod_aluno
        session["academia_id"] = self.academia_a.pk
        session.save()
        self.client_aluno.cookies[settings.SESSION_COOKIE_NAME] = (
            session.session_key)

    def linha(self, **extra):
        linha = {
            "aluno": self.cod_aluno,
            "email": "mariaa@exemplo.com",
            "valor": 100.0,
            "academia_id": self.academia_a.pk,
            "criado_em": timezone.now().isoformat(),
        }
        linha.update(extra)
        return linha

    def criar_pix(self, supabase, sdk):
        with patch.object(base, "sdk", sdk), \
                patch.object(base, "supabase", supabase), \
                patch.object(
                    base, "_modulo_ativo", return_value=True), \
                patch.object(
                    pagamentos_servicos, "plano_atual_do_aluno",
                    return_value={
                        "Cod_plano": self.dados["a"]["plano"].pk,
                        "valor_mensalidade": 100}), \
                patch.object(
                    base, "_linha",
                    return_value={
                        "nome": "MariaA", "sobrenome": "Silva",
                        "email": "mariaa@exemplo.com",
                        "academia_id": self.academia_a.pk}), \
                patch.object(base, "_notificar") as notificar:
            resposta = self.client_aluno.post(
                reverse("criar_pagamento_pix",
                        args=[self.cod_aluno]),
                {"nome": "MariaA Silva",
                 "email": "mariaa@exemplo.com",
                 "identificationType": "CPF",
                 "identificationNumber": CPF_VALIDO},
                HTTP_X_REQUESTED_WITH="fetch")
        return resposta, notificar

    def webhook(self, supabase, sdk, mp_id):
        with patch.object(
                pagamentos_servicos, "assinatura_webhook_valida",
                return_value=True), \
                patch.object(base, "sdk", sdk), \
                patch.object(base, "supabase", supabase), \
                patch.object(
                    base, "_linha",
                    return_value={
                        "nome": "MariaA", "sobrenome": "Silva",
                        "email": "mariaa@exemplo.com",
                        "academia_id": self.academia_a.pk}), \
                patch.object(base, "_notificar") as notificar:
            resposta = Client().post(
                reverse("webhook_mercadopago"),
                data=json.dumps({"data": {"id": mp_id}}),
                content_type="application/json")
        return resposta, notificar

    def referencia_atual(self, geracao=0):
        return pix_mod.referencia(
            self.academia_a.pk, self.cod_aluno,
            pix_mod.competencia_atual(),
            self.dados["a"]["plano"].pk, 100.0, geracao=geracao)


class PixIdempotenciaTests(PixFluxoBase):
    def test_clique_duplo_devolve_pendente_sem_criar_outro(self):
        supabase = FakeSupabaseComEstado()
        sdk = sdk_pix()
        r1, notificar1 = self.criar_pix(supabase, sdk)
        r2, notificar2 = self.criar_pix(supabase, sdk)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(
            sdk.payment.return_value.create.call_count, 1)
        self.assertEqual(
            r1.json()["mp_payment_id"], r2.json()["mp_payment_id"])
        self.assertEqual(len(supabase.tabelas["pagamentos"]), 1)
        self.assertEqual(
            supabase.tabelas["pagamentos"][0]["status"], "pending")
        self.assertEqual(notificar1.call_count, 1)
        self.assertEqual(notificar2.call_count, 0)

    def test_aprovado_na_competencia_bloqueia_novo_pix(self):
        supabase = FakeSupabaseComEstado([self.linha(
            status="approved", mp_payment_id="mp-pago",
            qr_code="qr")])
        sdk = sdk_pix()
        resposta, _ = self.criar_pix(supabase, sdk)
        self.assertNotEqual(resposta.status_code, 200)
        self.assertIn("já consta como paga", resposta.json()["error"])
        sdk.payment.return_value.create.assert_not_called()
        sdk.payment.return_value.update.assert_not_called()

    def test_pendente_antigo_sem_cancelar_bloqueia_novo_qr(self):
        antigo = self.linha(
            status="pending", mp_payment_id="mp-antigo",
            qr_code="qr-antigo", valor=80.0)
        supabase = FakeSupabaseComEstado([antigo])
        sdk = sdk_pix()
        sdk.payment.return_value.update.return_value = {
            "response": {"status": "pending"}}
        resposta, _ = self.criar_pix(supabase, sdk)
        self.assertNotEqual(resposta.status_code, 200)
        self.assertIn(
            "cancelar o Pix pendente anterior",
            resposta.json()["error"])
        sdk.payment.return_value.create.assert_not_called()

    def test_expirado_libera_novo_pix_com_outra_referencia(self):
        supabase = FakeSupabaseComEstado([self.linha(
            status="expired", mp_payment_id="mp-expirado",
            qr_code="qr")])
        sdk = sdk_pix(mp_id="mp-depois")
        resposta, _ = self.criar_pix(supabase, sdk)
        self.assertEqual(resposta.status_code, 200)
        payload = sdk.payment.return_value.create.call_args.args[0]
        self.assertEqual(
            payload["external_reference"],
            self.referencia_atual(geracao=1))


class PixWebhookTests(PixFluxoBase):
    def test_webhook_repetido_notifica_admin_uma_vez(self):
        supabase = FakeSupabaseComEstado([self.linha(
            status="pending", mp_payment_id="mp-1", qr_code="qr")])
        sdk = sdk_pix(
            status="approved", referencia=self.referencia_atual())
        r1, notificar1 = self.webhook(supabase, sdk, "mp-1")
        r2, notificar2 = self.webhook(supabase, sdk, "mp-1")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(
            supabase.tabelas["pagamentos"][0]["status"], "approved")
        self.assertIsNotNone(
            supabase.tabelas["pagamentos"][0].get("data_pagamento"))
        self.assertEqual(notificar1.call_count, 1)
        self.assertEqual(notificar2.call_count, 0)
        destinos = notificar1.call_args.args[1]
        self.assertEqual(destinos, [("admin", None)])

    def test_webhook_orfao_reconcilia_no_tenant_certo(self):
        supabase = FakeSupabaseComEstado()
        sdk = sdk_pix(
            status="approved", referencia=self.referencia_atual())
        resposta, notificar = self.webhook(supabase, sdk, "mp-orfao")
        self.assertEqual(resposta.status_code, 200)
        linhas = supabase.tabelas["pagamentos"]
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0]["status"], "approved")
        self.assertEqual(linhas[0]["aluno"], self.cod_aluno)
        self.assertEqual(
            linhas[0]["academia_id"], self.academia_a.pk)
        self.assertEqual(notificar.call_count, 1)

    def test_webhook_orfao_divergente_nao_aprova(self):
        supabase = FakeSupabaseComEstado()
        sdk = sdk_pix(
            status="approved", referencia=self.referencia_atual(),
            valor=50.0)
        resposta, notificar = self.webhook(supabase, sdk, "mp-div")
        self.assertEqual(resposta.json()["status"], "divergent")
        self.assertEqual(supabase.tabelas["pagamentos"], [])
        notificar.assert_not_called()
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="pix_webhook_divergente").exists())

    def test_aprovado_nao_regride_para_cancelado(self):
        supabase = FakeSupabaseComEstado([self.linha(
            status="approved", mp_payment_id="mp-2", qr_code="qr")])
        sdk = sdk_pix(
            status="cancelled", referencia=self.referencia_atual())
        resposta, notificar = self.webhook(supabase, sdk, "mp-2")
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(
            supabase.tabelas["pagamentos"][0]["status"], "approved")
        notificar.assert_not_called()


class ProducaoSettingsTests(SimpleTestCase):
    def _carregar_settings(self, env):
        import importlib
        import os

        import erpway.settings as modulo

        with patch.dict(os.environ, env, clear=False):
            return importlib.reload(modulo)

    def tearDown(self):
        import importlib

        import erpway.settings as modulo

        importlib.reload(modulo)

    def test_debug_off_liga_https_cookies_e_hsts(self):
        modulo = self._carregar_settings({
            "DJANGO_DEBUG": "False",
            "DJANGO_SECRET_KEY": "chave-de-teste",
            "DJANGO_ALLOWED_HOSTS": "erp.exemplo.com",
        })
        self.assertTrue(modulo.SESSION_COOKIE_SECURE)
        self.assertTrue(modulo.CSRF_COOKIE_SECURE)
        self.assertTrue(modulo.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(modulo.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertTrue(modulo.SECURE_SSL_REDIRECT)
        self.assertGreaterEqual(
            modulo.SECURE_HSTS_SECONDS, 31536000)
        self.assertEqual(modulo.X_FRAME_OPTIONS, "DENY")
        self.assertEqual(
            modulo.SESSION_COOKIE_AGE, 12 * 60 * 60)

    def test_debug_on_mantem_http_local(self):
        modulo = self._carregar_settings({
            "DJANGO_DEBUG": "True",
        })
        self.assertFalse(modulo.SESSION_COOKIE_SECURE)
        self.assertFalse(modulo.SECURE_SSL_REDIRECT)
        self.assertEqual(modulo.SECURE_HSTS_SECONDS, 0)

    def test_redis_url_seleciona_cache_compartilhado(self):
        modulo = self._carregar_settings({
            "DJANGO_DEBUG": "False",
            "REDIS_URL": "redis://localhost:6379/0",
        })
        self.assertTrue(modulo.CACHE_COMPARTILHADO)
        self.assertIn(
            "RedisCache", modulo.CACHES["default"]["BACKEND"])
        modulo = self._carregar_settings({
            "DJANGO_DEBUG": "False",
            "REDIS_URL": "",
        })
        self.assertFalse(modulo.CACHE_COMPARTILHADO)
        self.assertIn(
            "LocMemCache", modulo.CACHES["default"]["BACKEND"])


@DONO
class DoisFatoresDonoTests(DuasAcademiasBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        DoisFatoresDono.objects.all().delete()
        self.dono = get_user_model().objects.create_user(
            "jonathan-dono", password="senha-dono-teste")

    def _buscar_dono(self):
        linha = {
            "id": self.dono.pk, "username": self.dono.username,
            "password": self.dono.password,
            "email": self.dono.email, "is_active": True,
            "is_superuser": False, "is_staff": False,
        }
        return patch.object(
            autenticacao, "buscar_usuario", return_value=linha)

    def entrar_dono(self, client=None):
        client = client or Client()
        with self._buscar_dono():
            resposta = client.post(reverse("dono_login"), {
                "username": "jonathan-dono",
                "password": "senha-dono-teste"})
        return client, resposta

    def post_login(self, client, dados):
        with self._buscar_dono():
            return client.post(reverse("dono_login"), dados)

    def ativar(self, client):
        with self._buscar_dono():
            resposta = client.post(reverse("dono_dois_fatores"), {
                "acao": "iniciar", "password": "senha-dono-teste"})
        self.assertEqual(resposta.status_code, 200)
        segredo = resposta.context["segredo"]
        codigos = resposta.context["codigos_recuperacao"]
        self.assertTrue(segredo)
        self.assertEqual(len(codigos), 8)
        codigo = dois_fatores.codigo_totp(segredo)
        with self._buscar_dono():
            resposta = client.post(reverse("dono_dois_fatores"), {
                "acao": "confirmar", "codigo": codigo,
                "password": "senha-dono-teste"})
        self.assertEqual(resposta.status_code, 302)
        registro = DoisFatoresDono.objects.get(usuario=self.dono)
        self.assertTrue(registro.ativo)
        self.assertNotIn(segredo, registro.segredo_cifrado)
        return segredo, codigos

    def test_dono_sem_2fa_so_alcanca_ativacao(self):
        client, resposta = self.entrar_dono()
        self.assertEqual(resposta.status_code, 302)
        painel = client.get(reverse("dono_dashboard"))
        self.assertEqual(painel.status_code, 302)
        self.assertEqual(painel.url, reverse("dono_dois_fatores"))
        ativacao = client.get(reverse("dono_dois_fatores"))
        self.assertContains(ativacao, "Ativar dois fatores")

    def test_ativar_logar_com_codigo_e_errado_recusa(self):
        client, _ = self.entrar_dono()
        segredo, _codigos = self.ativar(client)

        client2, resposta = self.entrar_dono()
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Código de dois fatores")
        # Sem o codigo, a area do dono nao abre.
        self.assertEqual(
            client2.get(reverse("dono_dashboard")).status_code, 302)
        errado = self.post_login(client2, {"codigo": "000000"})
        self.assertContains(errado, "Código inválido")
        # O codigo da confirmacao ja foi consumido (M04): o login
        # usa o passo seguinte, dentro da janela.
        certo = self.post_login(client2, {
            "codigo": dois_fatores.codigo_totp(
                segredo, quando=time.time() + 30)})
        self.assertEqual(certo.status_code, 302)
        with patch.object(base, "supabase", self.fake_tudo()):
            self.assertEqual(
                client2.get(reverse("dono_dashboard")).status_code,
                200)
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="dois_fatores_ativado").exists())

    def test_recuperacao_uso_unico_e_desativar(self):
        client, _ = self.entrar_dono()
        _segredo, codigos = self.ativar(client)

        client2, _ = self.entrar_dono()
        resposta = self.post_login(client2, {"codigo": codigos[0]})
        self.assertEqual(resposta.status_code, 302)

        client3, _ = self.entrar_dono()
        repetido = self.post_login(client3, {"codigo": codigos[0]})
        self.assertContains(repetido, "Código inválido")

        # Desativar exige senha + codigo valido.
        with self._buscar_dono():
            recusado = client2.post(
                reverse("dono_dois_fatores"), {
                    "acao": "desativar", "password": "errada",
                    "codigo": codigos[1]})
        self.assertContains(recusado, "Senha atual inválida")
        self.assertTrue(DoisFatoresDono.objects.filter(
            usuario=self.dono, ativo=True).exists())
        with self._buscar_dono():
            desativado = client2.post(
                reverse("dono_dois_fatores"), {
                    "acao": "desativar",
                    "password": "senha-dono-teste",
                    "codigo": codigos[1]})
        self.assertEqual(desativado.status_code, 302)
        self.assertFalse(DoisFatoresDono.objects.filter(
            usuario=self.dono).exists())
        self.assertTrue(AuditoriaPlataforma.objects.filter(
            acao="dois_fatores_desativado").exists())

    def test_sem_chave_de_cifra_ativacao_recusada(self):
        client, _ = self.entrar_dono()
        with override_settings(ERP_2FA_ENCRYPTION_KEY=""), \
                self._buscar_dono():
            resposta = client.post(reverse("dono_dois_fatores"), {
                "acao": "iniciar", "password": "senha-dono-teste"})
        self.assertContains(resposta, "ERP_2FA_ENCRYPTION_KEY")
        self.assertFalse(DoisFatoresDono.objects.filter(
            usuario=self.dono).exists())
