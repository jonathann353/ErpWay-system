"""Completar cadastro e modal na tela da pessoa, sem pagina nova."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from unittest.mock import patch

from aluno.dominios.core import base

from .tests_b01 import DuasAcademiasBase


class ModalCadastroTests(DuasAcademiasBase):
    def setUp(self):
        super().setUp()
        patcher = patch.object(base, "supabase", self.fake_tudo())
        patcher.start()
        self.addCleanup(patcher.stop)

    def _cliente(self, papel):
        registro = self.dados["a"][papel]
        usuario = get_user_model().objects.create_user(
            f"{papel}-modal")
        registro.id_auth = usuario.pk if papel == "aluno" else usuario
        registro.save(update_fields=["id_auth"])
        cliente = Client()
        sessao = cliente.session
        sessao.update({
            "user_id": usuario.pk, "username": usuario.username,
            "papel": papel, "academia_id": self.academia_a.pk,
            "academia_nome": self.academia_a.nome,
            f"cod_{papel}": getattr(registro, f"cod_{papel}"),
        })
        sessao.save()
        cliente.cookies[settings.SESSION_COOKIE_NAME] = \
            sessao.session_key
        return cliente, registro

    def test_modal_nas_telas_e_rota_direta_abre_modal(self):
        for papel, rota in (
                ("aluno", "perfil"), ("instrutor",
                                      "dashboard_instrutor")):
            cliente, registro = self._cliente(papel)
            codigo = getattr(registro, f"cod_{papel}")
            resposta = cliente.get(reverse(
                rota, kwargs={f"cod_{papel}": codigo}))
            self.assertEqual(resposta.status_code, 200)
            self.assertContains(
                resposta, 'id="modalCompletarCadastro"')
            self.assertContains(
                resposta, "data-abrir-completar-cadastro")
            self.assertContains(resposta, "Complete seu cadastro")
            direta = cliente.get(reverse("completar_cadastro"))
            self.assertEqual(direta.status_code, 302)
            self.assertIn("cadastro=aberto", direta.url)
            aberta = cliente.get(direta.url)
            self.assertContains(
                aberta,
                'id="modalCompletarCadastro" class="erp-modal"')

    def test_erro_reabre_modal_com_digitado_e_pular_fecha(self):
        cliente, registro = self._cliente("instrutor")
        resposta = cliente.post(reverse("completar_cadastro"), {
            "nome": "Nome Digitado", "funcao": "Dança",
        }, follow=True)
        self.assertContains(resposta, "Nome Digitado")
        self.assertContains(
            resposta, 'id="modalCompletarCadastro" class="erp-modal"')
        registro.refresh_from_db()
        self.assertNotEqual(registro.nome, "Nome Digitado")
        resposta = cliente.post(reverse("completar_cadastro"), {
            "acao": "pular"})
        self.assertEqual(resposta.status_code, 302)
        self.assertNotIn("cadastro=aberto", resposta.url)


class ValidacaoFeedbackTests(ModalCadastroTests):
    def test_ciencia_obrigatoria_marcada_e_pular_sem_validar(self):
        cliente, registro = self._cliente("instrutor")
        resposta = cliente.post(reverse("completar_cadastro"), {
            "nome": "Nome Digitado", "funcao": "Dança",
        }, follow=True)
        self.assertContains(
            resposta,
            'name="ciencia_privacidade" required aria-required="true"')
        self.assertContains(
            resposta, 'data-campos-invalidos="ciencia_privacidade"')
        self.assertContains(resposta, 'value="pular" formnovalidate')
        self.assertContains(resposta, "js/validacao.js")

    def test_sucesso_fecha_modal_e_mostra_popup(self):
        cliente, registro = self._cliente("instrutor")
        resposta = cliente.post(reverse("completar_cadastro"), {
            "nome": registro.nome,
            "ciencia_privacidade": "on",
        }, follow=True)
        self.assertNotContains(
            resposta, 'id="modalCompletarCadastro" class="erp-modal"')
        self.assertContains(resposta, 'data-erp-popup="success"')
        self.assertContains(resposta, "js/validacao.js")

    def test_assets_validacao_e_popup_em_todas_as_telas(self):
        from pathlib import Path
        raiz = Path(settings.BASE_DIR)
        js = (raiz / "static/js/validacao.js").read_text()
        css = (raiz / "static/css/identidade.css").read_text()
        dono_css = (raiz / "static/css/dono.css").read_text()
        for trecho in ("campo-invalido", "aria-invalid",
                       "aria-describedby", "erpPopupSucesso",
                       "formNoValidate", "stopImmediatePropagation"):
            self.assertIn(trecho, js)
        for trecho in (".campo-invalido", ".campo-erro",
                       ".erp-popup", "#ef4444"):
            self.assertIn(trecho, css)
            self.assertIn(trecho, dono_css)
        telas = (
            "aluno/dashboard.html", "aluno/perfil.html",
            "instrutor/dashboard.html", "plataforma/dono.html",
            "plataforma/convite_aceitar.html",
            "plataforma/importacao.html",
            "plataforma/conferencia.html", "lgpd/meus_dados.html",
            "accounts/login.html", "plataforma/login_dono.html",
        )
        for tela in telas:
            texto = (raiz / "templates" / tela).read_text()
            self.assertIn('include "feedback.html"', texto, tela)
