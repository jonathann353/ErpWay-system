"""Nome da academia nas telas admin/instrutor/aluno.

A marca do menu/topo vem do tenant revalidado no servidor,
nunca de parametro do cliente. Legado sem academia e area do
dono mantem Way Systems.
"""

from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from aluno.dominios.core import base
from aluno.tests_b01 import DuasAcademiasBase


def _sessao(client, usuario, papel, academia=None, **extra):
    session = client.session
    session["user_id"] = usuario.pk
    session["username"] = usuario.username
    session["papel"] = papel
    if academia is not None:
        session["academia_id"] = academia.pk
        session["academia_nome"] = academia.nome
    session.update(extra)
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
    return client


class NomeAcademiaTests(DuasAcademiasBase):
    def test_admin_ve_nome_da_propria_academia(self):
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = self.client.get(
                reverse("dashboard"),
                {"academia_nome": "Academia B"})
        self.assertContains(
            resposta, "<strong>Academia A</strong>")
        self.assertContains(
            resposta, "Dashboard Principal | Academia A")
        self.assertNotContains(resposta, "Academia B")
        self.assertNotContains(
            resposta, "<strong>Way <em>Systems</em></strong>")
        # Rodape da plataforma permanece.
        self.assertContains(
            resposta, f"© {timezone.localdate().year} ERP Way")

    def test_instrutor_e_aluno_veem_nome_da_academia(self):
        User = get_user_model()
        instrutor = self.dados["a"]["instrutor"]
        aluno = self.dados["a"]["aluno"]
        usuario_i = User.objects.create_user("igor-a")
        instrutor.id_auth = usuario_i
        instrutor.save(update_fields=["id_auth"])
        usuario_a = User.objects.create_user("maria-a")
        aluno.id_auth = usuario_a.pk
        aluno.save(update_fields=["id_auth"])

        cliente_i = _sessao(
            Client(), usuario_i, "instrutor", self.academia_a,
            cod_instrutor=instrutor.cod_instrutor)
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = cliente_i.get(reverse(
                "dashboard_instrutor",
                args=[instrutor.cod_instrutor]))
        self.assertContains(
            resposta, "<strong>Academia A</strong>")
        self.assertNotContains(resposta, "Academia B")

        cliente_a = _sessao(
            Client(), usuario_a, "aluno", self.academia_a,
            cod_aluno=aluno.cod_aluno)
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = cliente_a.get(reverse(
                "perfil", args=[aluno.cod_aluno]))
        self.assertContains(
            resposta, "<strong>Academia A</strong>")
        self.assertContains(resposta, "Meu Perfil | Academia A")
        self.assertNotContains(resposta, "Academia B")

    def test_legado_sem_academia_mantem_way_systems(self):
        cliente = _sessao(Client(), self.admin_a, "admin")
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = cliente.get(reverse("dashboard"))
        self.assertContains(
            resposta, "<strong>Way <em>Systems</em></strong>")
        self.assertNotContains(resposta, "Academia A")

    def test_nome_com_html_e_escapado(self):
        self.academia_a.nome = "Fit <script>alert(1)</script>"
        self.academia_a.save(update_fields=["nome"])
        with patch.object(base, "supabase", self.fake_tudo()):
            resposta = self.client.get(reverse("dashboard"))
        self.assertContains(
            resposta, "Fit &lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(
            resposta, "<script>alert(1)</script>")

    @override_settings(PLATFORM_OWNER_USERNAMES=("dono-nome",))
    def test_dono_mantem_way_systems_plataforma(self):
        dono = get_user_model().objects.create_user("dono-nome")
        from aluno.tests_dono import ativar_2fa_registro
        ativar_2fa_registro(dono)
        cliente = _sessao(Client(), dono, "dono_plataforma")
        resposta = cliente.get(reverse("dono_dashboard"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Way")
        self.assertNotContains(
            resposta, "<strong>Academia A</strong>")
