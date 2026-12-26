"""Detecção de tabelas: ausência real != falha transitória.

Regressão do banner do dono após a 0013: pré-checagem dizia
ja_aplicadas (14/14) e a área do dono dizia que as tabelas não
foram aplicadas, com zero academias. Falha de leitura não pode
virar migration ausente.
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.urls import reverse

from .dominios.contas import autenticacao
from .dominios.core import imagens, schema
from .dominios.plataforma import base_dono
from .models_plataforma import Academia
from .tests_dono import DADOS, ativar_2fa_registro, sessao


class EstadoTabelasTests(TestCase):
    def test_presente_e_ausente_reais(self):
        self.assertEqual(
            schema.estado_tabelas(
                "default", ("plataforma_academia", "plataforma_imagem")),
            schema.DISPONIVEL)
        self.assertEqual(
            schema.estado_tabelas(
                "default", ("plataforma_academia", "tabela_que_nao_existe")),
            schema.AUSENTE)

    def test_falha_transitoria_repete_e_recupera(self):
        original = schema._consultar
        chamadas = {"n": 0}

        def instavel(alias_banco, nomes):
            chamadas["n"] += 1
            if chamadas["n"] == 1:
                raise OperationalError("conexao caiu")
            return original(alias_banco, nomes)

        with patch.object(schema, "_consultar", side_effect=instavel):
            self.assertEqual(
                schema.estado_tabelas(
                    "default", ("plataforma_academia",)),
                schema.DISPONIVEL)
        self.assertEqual(chamadas["n"], 2)

    def test_falha_persistente_e_transitorio_nunca_ausente(self):
        with patch.object(
                schema, "_consultar",
                side_effect=OperationalError("sem conexao")):
            self.assertEqual(
                schema.estado_tabelas(
                    "default", ("plataforma_academia",)),
                schema.TRANSITORIO)


@override_settings(PLATFORM_OWNER_USERNAMES=("jonathan-dono",))
class AreaDoDonoEstadoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dono = get_user_model().objects.create_user(
            "jonathan-dono", password="<redacted>")

    def setUp(self):
        ativar_2fa_registro(self.dono)
        sessao(self.client, self.dono,
               autenticacao.PAPEL_DONO_PLATAFORMA)

    def test_ausente_real_mantem_banner_de_migration(self):
        with patch.object(base_dono, "_estado_plataforma",
                          return_value=schema.AUSENTE):
            resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(
            resposta, "ainda não foram aplicadas no banco")

    def test_transitorio_e_503_sem_falar_em_migration(self):
        Academia.objects.create(
            nome="Academia Real", slug="academia-real",
            documento="12345678000190",
            nome_responsavel="Carla Souza",
            email_responsavel="carla@exemplo.com")
        with patch.object(base_dono, "_estado_plataforma",
                          return_value=schema.TRANSITORIO):
            resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.status_code, 503)
        self.assertContains(
            resposta, "Não foi possível confirmar o banco",
            status_code=503)
        self.assertNotContains(
            resposta, "ainda não foram aplicadas no banco",
            status_code=503)

    def test_disponivel_mostra_academia_e_logo_no_modal(self):
        academia = Academia.objects.create(
            nome="Academia Real", slug="academia-real",
            documento="12345678000190",
            nome_responsavel="Carla Souza",
            email_responsavel="carla@exemplo.com")
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Academia Real")
        self.assertContains(
            resposta, f"modal-academia-{academia.pk}")
        self.assertNotContains(
            resposta, "ainda não foram aplicadas no banco")

    def test_escrita_transitoria_nao_culpa_migration(self):
        with patch.object(base_dono, "_estado_plataforma",
                          return_value=schema.TRANSITORIO):
            resposta = self.client.post(
                reverse("dono_academia_criar"), DADOS, follow=True)
        self.assertContains(
            resposta, "Não foi possível confirmar o banco",
            status_code=503)
        self.assertNotContains(
            resposta, "ainda não foram aplicadas no banco",
            status_code=503)
        self.assertEqual(Academia.objects.count(), 0)


class ImagensCacheTests(TestCase):
    def setUp(self):
        imagens._disponivel_cache.clear()

    def tearDown(self):
        imagens._disponivel_cache.clear()

    def test_ausencia_nao_fica_preso_no_cache(self):
        with patch.object(schema, "estado_tabelas",
                          return_value=schema.AUSENTE):
            self.assertFalse(imagens.disponivel())
        # Expira a janela curta: aplicar a migration libera sem
        # reiniciar o servidor.
        chave = imagens.alias()
        imagens._disponivel_cache[chave] = (False, 0)
        with patch.object(schema, "estado_tabelas",
                          return_value=schema.DISPONIVEL):
            self.assertTrue(imagens.disponivel())
