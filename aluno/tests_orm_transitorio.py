"""OperationalError transitório não desloga nem vira 403."""
import time
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import Client, TestCase
from django.urls import reverse

from aluno.dominios.core import base, middleware
from aluno.dominios.core.leituras_orm import base as leituras_base
from aluno.models_plataforma import Academia, VinculoAcademia
from erpway.database import montar_configuracao_banco_erp


class OrmTransitorioTests(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(
            "admin-transitorio", password="x")
        self.academia = Academia.objects.create(
            nome="Academia Teste", slug="academia-teste",
            email_responsavel="admin@exemplo.com",
            status=Academia.Status.ATIVA)
        VinculoAcademia.objects.create(
            usuario=self.usuario, academia=self.academia,
            papel="admin", ativo=True)

    def cliente(self, idade_snapshot=None):
        client = Client()
        session = client.session
        session.update({
            "user_id": self.usuario.pk,
            "username": self.usuario.username,
            "papel": "admin",
            "academia_id": self.academia.pk,
            "academia_nome": self.academia.nome,
        })
        if idade_snapshot is not None:
            session["_revalidacao_snapshot"] = {
                "em": time.time() - idade_snapshot,
                "user_id": self.usuario.pk,
                "academia_id": self.academia.pk,
                "nome": self.academia.nome,
                "status": "ativa",
                "somente_leitura": False,
                "trial_termina_em": None,
                "pix_manual_ativo": True,
            }
        session.save()
        client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
        return client

    def test_config_reusa_conexao_e_health_check(self):
        config = montar_configuracao_banco_erp({
            "ERP_DB_HOST": "host", "ERP_DB_NAME": "postgres",
            "ERP_DB_USER": "usuario", "ERP_DB_PASSWORD": "x"})
        self.assertEqual(config["CONN_MAX_AGE"], 60)
        self.assertTrue(config["CONN_HEALTH_CHECKS"])
        self.assertEqual(config["OPTIONS"]["keepalives"], 1)

    def test_leitura_orm_repete_so_falha_transitoria(self):
        chamadas = {"n": 0}
        def consulta():
            chamadas["n"] += 1
            if chamadas["n"] < 3:
                raise OperationalError("conexao caiu")
            return [{"ok": True}]
        with patch.object(leituras_base, "orm_configurado",
                          return_value=True), \
                patch.object(leituras_base._time, "sleep"):
            resultado = leituras_base._ler(
                "teste", consulta, lambda: [{"fallback": True}])
        self.assertEqual(resultado, [{"ok": True}])
        self.assertEqual(chamadas["n"], 3)

    def test_polling_com_snapshot_tolera_falha_sem_logout(self):
        client = self.cliente(idade_snapshot=60)
        with patch.object(
                middleware, "_consulta_com_retry",
                side_effect=OperationalError("pooler ocupado")), \
                patch.object(base.servicos_notificacoes, "listar",
                             return_value={"notificacoes": []}):
            resposta = client.get(reverse("notificacoes"))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(client.session.get("user_id"), self.usuario.pk)

    def test_sem_snapshot_falha_vira_503_nao_403(self):
        client = self.cliente()
        with patch.object(
                middleware, "_consulta_com_retry",
                side_effect=OperationalError("pooler ocupado")):
            resposta = client.get(reverse("notificacoes"))
        self.assertEqual(resposta.status_code, 503)
        self.assertEqual(client.session.get("user_id"), self.usuario.pk)

    def test_escrita_nao_usa_tolerancia(self):
        client = self.cliente(idade_snapshot=60)
        with patch.object(
                middleware, "_consulta_com_retry",
                side_effect=OperationalError("pooler ocupado")):
            resposta = client.post(reverse("gerenciar_plano"), {})
        self.assertEqual(resposta.status_code, 503)
        self.assertEqual(client.session.get("user_id"), self.usuario.pk)

    def test_suspensao_real_continua_403(self):
        self.academia.status = Academia.Status.SUSPENSA
        self.academia.save(update_fields=["status"])
        resposta = self.cliente().get(reverse("dashboard"))
        self.assertEqual(resposta.status_code, 403)
        self.assertContains(resposta, "suspensa", status_code=403)
