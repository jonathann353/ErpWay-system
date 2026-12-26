"""Pacote 6: rate limit distribuido, 2FA sem reuso, POST-only.

M03 spraying de muitos IPs contra uma conta e barrado pelo
contador da conta, sem trancar a vitima para sempre; M04 TOTP
aceito uma unica vez, ativacao com reautenticacao e limite, dono
sem 2FA so alcanca a ativacao; B01 logout/sincronizar Pix por
GET recusados e por POST funcionando.
"""

import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .dominios.contas import autenticacao
from .dominios.plataforma import base_dono, dois_fatores
from .models_plataforma import DoisFatoresDono
from .tests_dono import ativar_2fa_registro, sessao


class RateLimitDistribuidoTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_spraying_de_muitos_ips_barra_pela_conta(self):
        with override_settings(LOGIN_MAX_TENTATIVAS_CONTA=5):
            for i in range(5):
                autenticacao.login_registrar_falha(
                    f"10.0.0.{i}", "vitima", area="academia")
            # IP novo, par limpo: mesmo assim o atraso da conta vale.
            self.assertTrue(autenticacao.login_bloqueado(
                "10.9.9.9", "vitima", area="academia"))
            self.assertGreater(
                autenticacao.login_espera_segundos(
                    "10.9.9.9", "vitima", area="academia"), 0)

    def test_vitima_nao_fica_trancada_para_sempre(self):
        with override_settings(LOGIN_MAX_TENTATIVAS_CONTA=3):
            for i in range(3):
                autenticacao.login_registrar_falha(
                    f"10.0.1.{i}", "vitima", area="academia")
            self.assertTrue(autenticacao.login_bloqueado(
                "10.9.9.8", "vitima", area="academia"))
            # Atraso progressivo vence: ultima falha antiga libera.
            chave = autenticacao._chave_escopo(
                "conta", "academia", "vitima", "10.9.9.8")
            cache.set(chave + ":ultima", time.time() - 3600,
                      timeout=900)
            self.assertFalse(autenticacao.login_bloqueado(
                "10.9.9.8", "vitima", area="academia"))
            # Sucesso limpa par+conta.
            autenticacao.login_limpar_falhas(
                "10.9.9.8", "vitima", area="academia")
            self.assertEqual(
                autenticacao._contadores(
                    "10.9.9.8", "vitima", "academia")["conta"], 0)

    def test_ip_compartilhado_e_global_tem_teto(self):
        with override_settings(LOGIN_MAX_TENTATIVAS_IP=3,
                               LOGIN_MAX_TENTATIVAS_GLOBAL=100):
            for i in range(3):
                autenticacao.login_registrar_falha(
                    "10.0.2.1", f"conta{i}", area="academia")
            self.assertTrue(autenticacao.login_bloqueado(
                "10.0.2.1", "outra", area="academia"))
            self.assertFalse(autenticacao.login_bloqueado(
                "10.0.2.2", "outra", area="academia"))
        cache.clear()
        with override_settings(LOGIN_MAX_TENTATIVAS_GLOBAL=2):
            autenticacao.login_registrar_falha(
                "10.0.3.1", "a", area="dono")
            autenticacao.login_registrar_falha(
                "10.0.3.2", "b", area="dono")
            self.assertTrue(autenticacao.login_bloqueado(
                "10.0.3.3", "c", area="dono"))

    def test_par_conta_ip_mantem_teto_duro(self):
        for _ in range(5):
            autenticacao.login_registrar_falha(
                "10.0.4.1", "alguem", area="academia")
        self.assertTrue(autenticacao.login_bloqueado(
            "10.0.4.1", "alguem", area="academia"))


@override_settings(PLATFORM_OWNER_USERNAMES=("jonathan-dono",))
class DoisFatoresSemReusoTests(TestCase):
    def setUp(self):
        cache.clear()
        self.dono = get_user_model().objects.create_user(
            "jonathan-dono", password="senha-dono-teste")
        self.segredo = dois_fatores.gerar_segredo()
        self.registro = DoisFatoresDono.objects.create(
            usuario=self.dono, ativo=True,
            segredo_cifrado=dois_fatores.cifrar_segredo(self.segredo),
            codigos_recuperacao=[])

    def test_totp_repetido_na_janela_recusado(self):
        codigo = dois_fatores.codigo_totp(self.segredo)
        self.assertTrue(base_dono._codigo_dois_fatores_confere(
            self.registro, codigo))
        self.assertFalse(base_dono._codigo_dois_fatores_confere(
            self.registro, codigo))
        self.registro.refresh_from_db()
        self.assertIsNotNone(self.registro.ultimo_passo_totp)

    def test_dono_sem_2fa_so_ativacao_e_logout(self):
        self.registro.delete()
        sessao(self.client, self.dono,
               autenticacao.PAPEL_DONO_PLATAFORMA)
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, reverse("dono_dois_fatores"))
        self.assertEqual(
            self.client.get(
                reverse("dono_dois_fatores")).status_code, 200)
        self.assertEqual(
            self.client.post(reverse("dono_logout")).status_code, 200)

    def test_confirmar_exige_senha_e_tem_limite(self):
        self.registro.ativo = False
        self.registro.save(update_fields=["ativo"])
        sessao(self.client, self.dono,
               autenticacao.PAPEL_DONO_PLATAFORMA)
        linha = {"id": self.dono.pk, "username": self.dono.username,
                 "password": self.dono.password, "is_active": True}
        codigo = dois_fatores.codigo_totp(self.segredo)
        with patch.object(autenticacao, "buscar_usuario",
                          return_value=linha):
            sem_senha = self.client.post(
                reverse("dono_dois_fatores"),
                {"acao": "confirmar", "codigo": codigo,
                 "password": "errada"})
            self.assertContains(sem_senha, "Senha atual inválida")
            self.registro.refresh_from_db()
            self.assertFalse(self.registro.ativo)
            for _ in range(5):
                autenticacao.login_registrar_falha(
                    "127.0.0.1", "jonathan-dono",
                    area="dono-2fa-ativar")
            barrado = self.client.post(
                reverse("dono_dois_fatores"),
                {"acao": "confirmar", "codigo": codigo,
                 "password": "senha-dono-teste"})
            self.assertContains(barrado, autenticacao.LOGIN_BLOQUEIO)
            self.registro.refresh_from_db()
            self.assertFalse(self.registro.ativo)


class PostOnlyTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_logout_get_recusado_post_funciona(self):
        admin = get_user_model().objects.create_user("admin-p6")
        sessao(self.client, admin, "admin")
        self.assertEqual(
            self.client.get(reverse("logout")).status_code, 405)
        self.assertEqual(self.client.session.get("papel"), "admin")
        self.assertEqual(
            self.client.get(reverse("dono_logout")).status_code, 405)
        self.assertEqual(
            self.client.post(reverse("logout")).status_code, 200)
        sessao(self.client, admin, "admin")
        self.assertEqual(
            self.client.post(reverse("dono_logout")).status_code, 200)

    def test_sincronizar_pix_get_recusado(self):
        admin = get_user_model().objects.create_user("admin-pix-p6")
        sessao(self.client, admin, "admin")
        resposta = self.client.get(reverse(
            "atualizar_status_pagamento", args=["mp-1"]))
        self.assertEqual(resposta.status_code, 405)
