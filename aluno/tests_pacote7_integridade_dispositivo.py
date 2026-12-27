"""Pacote 7: integridade, flags, validação, dispositivo e step-up."""

import json
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .dominios.academia import servicos as academia_servicos
from .dominios.core import dispositivos
from .dominios.core.servicos import ContextoOperacao, ErroDominio
from .dominios.core.validacao import corpo_json_objeto
from .dominios.plataforma import dois_fatores
from .dominios.plataforma.forms_plataforma import MODULOS_PAGAMENTO
from .dominios.treinos import servicos as treinos_servicos
from .management.commands.preparar_migrations_fase1 import (
    MIGRATIONS_ALUNO, MIGRATIONS_ATE_0015, TABELAS_PLATAFORMA,
    classificar)
from .models_plataforma import Academia, DispositivoConfiavel, DoisFatoresDono


class FlagsFailClosedTests(SimpleTestCase):
    def test_erro_de_flag_fecha_modulo_da_academia_vinculada(self):
        academia = SimpleNamespace(
            modulo_ativo=Mock(side_effect=RuntimeError("banco")))
        contexto = ContextoOperacao(
            academia=academia, tenant_vinculado=True)
        self.assertFalse(contexto.modulo_ativo("pix_manual"))

    def test_legado_sem_tenant_preserva_padrao(self):
        self.assertTrue(ContextoOperacao().modulo_ativo("pix_manual"))
        self.assertFalse(ContextoOperacao(
            tenant_vinculado=True).modulo_ativo("pix_manual"))

    def test_dono_alterna_modulos_operacionais(self):
        nomes = {item[0] for item in MODULOS_PAGAMENTO}
        self.assertTrue({
            "aulas_experimentais", "notificacoes", "relatorios_pdf",
        }.issubset(nomes))


class ValidacaoApiTests(SimpleTestCase):
    def test_json_nao_objeto_recusado(self):
        pedido = RequestFactory().post(
            "/", data="[1,2]", content_type="application/json")
        with self.assertRaises(ValueError):
            corpo_json_objeto(pedido)

    def test_exercicios_teto_negativo_e_booleano(self):
        contexto = ContextoOperacao()
        with self.assertRaises(ErroDominio):
            treinos_servicos.adicionar_exercicios(
                contexto, {"exercicios": [{}] * 101}, lambda _: True)
        base = {"cod_treino": 1, "exercicio": "Supino", "serie": -1,
                "repeticao": 10, "intervalo": "60s"}
        with self.assertRaises(ErroDominio):
            treinos_servicos.adicionar_exercicios(
                contexto, {"exercicios": [base]}, lambda _: True)
        base["serie"] = True
        with self.assertRaises(ErroDominio):
            treinos_servicos.adicionar_exercicios(
                contexto, {"exercicios": [base]}, lambda _: True)

    def test_avaliacao_inf_futura_e_imc_do_servidor(self):
        contexto = ContextoOperacao()
        dados = {"cod_aluno": "1", "data_avaliacao": "2999-01-01",
                 "peso": "80", "altura": "1.8", "imc": "999",
                 "validade_ate": "2999-02-01"}
        with patch.object(
                treinos_servicos.leituras_orm,
                "coluna_validade_avaliacao_existe", return_value=True):
            with self.assertRaises(ErroDominio):
                treinos_servicos.salvar_avaliacao(
                    contexto, 2, dados, lambda _: True)
            dados["data_avaliacao"] = "2026-12-20"
            dados["validade_ate"] = "2027-01-20"
            dados["peso"] = "inf"
            with self.assertRaises(ErroDominio):
                treinos_servicos.salvar_avaliacao(
                    contexto, 2, dados, lambda _: True)

    def test_plano_matricula_negativa_e_infinito(self):
        for dados in (
                {"nome": "Mensal", "valor_mensal": "100",
                 "matricula": "-1"},
                {"nome": "Mensal", "valor_mensal": "inf",
                 "matricula": "0"}):
            with self.assertRaises(ErroDominio):
                academia_servicos.gerenciar_plano(
                    ContextoOperacao(), dados)

    def test_catalogo_rejeita_traversal_e_url_absoluta(self):
        self.assertFalse(treinos_servicos._gif_relativo_valido(
            "../segredo.gif"))
        self.assertFalse(treinos_servicos._gif_relativo_valido(
            "https://exemplo.test/x.gif"))
        self.assertTrue(treinos_servicos._gif_relativo_valido(
            "peito/supino.gif"))
        self.assertIn("/6eaf83c/", treinos_servicos.CATALOGO_GIF_BASE)


@override_settings(
    ERP_VINCULO_DISPOSITIVO_ATIVO=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="sistema@example.com")
class DispositivoTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.usuario = get_user_model().objects.create_user(
            "admin-p7", email="admin@example.com",
            password="senha-teste-p7")
        self.academia = Academia.objects.create(
            nome="Academia P7", slug="academia-p7",
            email_responsavel="resp@example.com")
        sessao = self.client.session
        sessao.update({
            "user_id": self.usuario.pk, "username": "admin-p7",
            "papel": "admin", "academia_id": self.academia.pk})
        sessao.save()
        self.client.cookies["sessionid"] = sessao.session_key
        self._vincular()

    def _vincular(self):
        pedido = RequestFactory().get("/")
        pedido.session = self.client.session
        pedido.COOKIES = {}
        resposta = dispositivos.vincular_primeiro_acesso(
            pedido, HttpResponse())
        pedido.session.save()
        self.client.cookies["sessionid"] = pedido.session.session_key
        self.client.cookies[dispositivos.COOKIE] = (
            resposta.cookies[dispositivos.COOKIE].value)

    def test_mesmo_dispositivo_e_rede_movel_nao_barram(self):
        resposta = self.client.get(
            reverse("dashboard"), REMOTE_ADDR="203.0.113.99")
        self.assertNotEqual(resposta.status_code, 302)
        registro = DispositivoConfiavel.objects.get()
        self.assertNotIn("203.0.113", registro.rede_hash)
        self.assertEqual(len(registro.dispositivo_hash), 64)

    def test_outro_dispositivo_step_up_email_e_reuso_mata_familia(self):
        sessao_antiga = self.client.cookies["sessionid"].value
        aparelho_antigo = self.client.cookies[dispositivos.COOKIE].value
        del self.client.cookies[dispositivos.COOKIE]
        resposta = self.client.get(reverse("dashboard"))
        self.assertIn("/confirmar-dispositivo/", resposta.url)
        errada = self.client.post(
            reverse("confirmar_dispositivo"),
            {"senha": "errada", "next": "/dashboard/"})
        self.assertEqual(errada.status_code, 403)
        certa = self.client.post(
            reverse("confirmar_dispositivo"),
            {"senha": "senha-teste-p7", "next": "/dashboard/"})
        self.assertEqual(certa.status_code, 302)
        self.assertEqual(certa.url, reverse("bem_vindo"))
        self.assertEqual(
            self.client.session["animacao_destino"], "/dashboard/")
        self.assertNotIn(b"data-animacao", errada.content)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("senha-teste", mail.outbox[0].body)
        sessao_atual = self.client.cookies["sessionid"].value
        aparelho_atual = self.client.cookies[dispositivos.COOKIE].value
        # Cookie antigo reaparece: família inteira revogada.
        self.client.cookies["sessionid"] = sessao_antiga
        self.client.cookies[dispositivos.COOKIE] = aparelho_antigo
        reuso = self.client.get(reverse("dashboard"))
        self.assertEqual(reuso.url, reverse("login"))
        self.client.cookies["sessionid"] = sessao_atual
        self.client.cookies[dispositivos.COOKIE] = aparelho_atual
        atual = self.client.get(reverse("dashboard"))
        self.assertEqual(atual.url, reverse("login"))

    def test_acao_sensivel_exige_step_up_recente(self):
        sessao = self.client.session
        sessao["step_up_em"] = int(time.time()) - 3600
        sessao.save()
        self.client.cookies["sessionid"] = sessao.session_key
        resposta = self.client.get(
            reverse("exportar_academia", args=["json"]))
        self.assertIn("/confirmar-dispositivo/", resposta.url)


@override_settings(
    ERP_VINCULO_DISPOSITIVO_ATIVO=True,
    PLATFORM_OWNER_USERNAMES=("dono-p7",))
class DonoStepUpTests(TestCase):
    def test_dono_confirma_com_2fa_nao_senha(self):
        cache.clear()
        dono = get_user_model().objects.create_user(
            "dono-p7", password="senha-dono-p7")
        segredo = dois_fatores.gerar_segredo()
        DoisFatoresDono.objects.create(
            usuario=dono, ativo=True,
            segredo_cifrado=dois_fatores.cifrar_segredo(segredo),
            codigos_recuperacao=[])
        sessao = self.client.session
        sessao.update({"user_id": dono.pk, "username": "dono-p7",
                       "papel": "dono_plataforma"})
        sessao.save()
        self.client.cookies["sessionid"] = sessao.session_key
        resposta = self.client.get(reverse("dono_dashboard"))
        self.assertIn("/confirmar-dispositivo/", resposta.url)
        codigo = dois_fatores.codigo_totp(segredo)
        certa = self.client.post(
            reverse("confirmar_dispositivo"),
            {"codigo": codigo, "next": "/dono/"})
        self.assertEqual(certa.status_code, 302)
        self.assertEqual(certa.url, reverse("bem_vindo"))
        self.assertEqual(
            self.client.session["animacao_destino"], "/dono/")


class MigrationPrecheckTests(SimpleTestCase):
    def test_0016_no_precheck(self):
        self.assertEqual(
            MIGRATIONS_ALUNO[-1],
            "0016_pacote7_dispositivo_integridade")
        self.assertIn(
            "plataforma_dispositivo_confiavel", TABELAS_PLATAFORMA)

    def test_cenario_pronto_0016(self):
        # classificar é provado em detalhe na suíte de migrations;
        # aqui só o contrato novo de nomes/cenário registrado.
        self.assertEqual(len(MIGRATIONS_ATE_0015), 15)
        self.assertTrue(callable(classificar))
