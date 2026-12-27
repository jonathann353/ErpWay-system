"""Residuos da auditoria de homologacao fechados em codigo."""

import hashlib
import hmac
import time
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from aluno.dominios.academia import servicos
from aluno.dominios.core.servicos import ErroDominio
from aluno.dominios.pagamentos import servicos as pagamentos
from aluno.management.commands.preparar_migrations_fase1 import (
    MIGRATIONS_ALUNO, classificar)


def _headers(ts, payment_id="123"):
    manifest = f"id:{payment_id};request-id:req;ts:{ts};"
    v1 = hmac.new(b"segredo", manifest.encode(),
                  hashlib.sha256).hexdigest()
    return {"x-signature": f"ts={ts},v1={v1}",
            "x-request-id": "req"}


@override_settings(MERCADO_PAGO_WEBHOOK_SECRET="segredo")
class WebhookFrescorTests(SimpleTestCase):
    def test_assinatura_recente_valida(self):
        ts = int(time.time() * 1000)
        self.assertTrue(pagamentos.assinatura_webhook_valida(
            _headers(ts), "123"))

    def test_replay_antigo_recusado(self):
        ts = int((time.time() - 3600) * 1000)
        self.assertFalse(pagamentos.assinatura_webhook_valida(
            _headers(ts), "123"))

    def test_ts_invalido_recusado(self):
        self.assertFalse(pagamentos.assinatura_webhook_valida(
            _headers("abc"), "123"))


class HigieneTests(SimpleTestCase):
    def test_fuso_e_idioma(self):
        self.assertEqual(settings.TIME_ZONE, "America/Sao_Paulo")
        self.assertEqual(settings.LANGUAGE_CODE, "pt-br")

    def test_migration_0018_registrada_no_precheck(self):
        self.assertEqual(MIGRATIONS_ALUNO[-2],
                         "0018_residuos_homologacao")


class AulaExperimentalResiduoTests(SimpleTestCase):
    def _contexto(self):
        class Ctx:
            academia_id = 1
            academia = object()
            ator = ("admin", None, "Admin")
            usuario_id = 1
            username = "admin"

            def exigir_escrita(self):
                pass

            def exigir_modulo(self, *a):
                pass
        return Ctx()

    def test_agendar_no_passado_recusa(self):
        with patch.object(servicos.base, "_linha",
                          return_value={"status": True}):
            with self.assertRaises(ErroDominio):
                servicos.agendar_aula_experimental(
                    self._contexto(),
                    {"nome": "V", "cod_instrutor": 1,
                     "data_aula": "2020-01-01", "hora_aula": "10:00"})

    def test_agendar_instrutor_inativo_recusa(self):
        with patch.object(servicos.base, "_linha",
                          return_value={"status": False}):
            with self.assertRaises(ErroDominio):
                servicos.agendar_aula_experimental(
                    self._contexto(),
                    {"nome": "V", "cod_instrutor": 1,
                     "data_aula": "2999-01-01", "hora_aula": "10:00"})
