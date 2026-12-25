"""Mobile-first das tres telas e ciencia que nao se repete."""

from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from .dominios.academia import onboarding
from .dominios.core import lgpd
from .models_plataforma import ConsentimentoTitular
from .tests_fase6 import Fase6Base
from unittest.mock import patch

from django.test import Client

from .dominios.core import base


class MobileTresTelasTests(SimpleTestCase):
    def test_barra_quatro_mais_mais_e_sem_drawer(self):
        raiz = Path(settings.BASE_DIR)
        telas = {
            "aluno/dashboard.html": ("Alunos", "Agenda",
                                     "Faturamento", "Importação"),
            "instrutor/dashboard.html": ("Alunos", "Treinos",
                                         "Agenda", "Conferência"),
            "aluno/perfil.html": ("Treino", "Pix", "Progresso",
                                  "Meu cadastro"),
        }
        for tela, rotulos in telas.items():
            texto = (raiz / "templates" / tela).read_text()
            self.assertIn('class="erp-bottombar"', texto, tela)
            self.assertIn("data-abrir-mais", texto, tela)
            self.assertIn(">Mais</button>", texto, tela)
            self.assertIn("pv-mais-folha", texto, tela)
            self.assertIn("data-fechar-mais", texto, tela)
            self.assertIn("pv-acoes-topo", texto, tela)
            self.assertIn("data-kpi-carrossel", texto, tela)
            self.assertIn("js/mobile.js", texto, tela)
            self.assertNotIn('id="mobileMenu"', texto, tela)
            for rotulo in rotulos:
                self.assertIn(rotulo, texto, (tela, rotulo))
            barra = texto.split('class="erp-bottombar"', 1)[1]
            barra = barra.split("</nav>", 1)[0]
            itens = barra.count("<a ") + barra.count("<button ")
            self.assertEqual(itens, 5, (tela, barra))

    def test_css_mobile_compacto_e_js_detalhe(self):
        raiz = Path(settings.BASE_DIR)
        css = (raiz / "static/css/identidade.css").read_text()
        js = (raiz / "static/js/mobile.js").read_text()
        for trecho in (".pv-acoes-topo", ".pv-mais-folha",
                       "env(safe-area-inset-bottom)",
                       "-webkit-line-clamp:2",
                       ".erp-kpi-card.expandido",
                       "min-height:104px",
                       ".pv-kpi-pagina{display:contents}",
                       "scroll-snap-type:x mandatory",
                       "scroll-snap-align:start",
                       "flex:0 0 100%",
                       "grid-auto-rows:1fr",
                       ".pv-kpi-ponto.ativo"):
            self.assertIn(trecho, css)
        for trecho in ("data-abrir-mais", "Escape",
                       "pv-kpi-detalhe-btn", "aria-expanded",
                       "data-kpi-carrossel", "i += 4",
                       "pv-kpi-pagina", "pv-kpi-pontos",
                       "aria-current", "pointermove",
                       "deslizou"):
            self.assertIn(trecho, js)


class CienciaNaoRepeteTests(Fase6Base):
    def test_vigente_nao_pede_nem_duplica_e_versao_nova_pede(self):
        aluno = self.dados["a"]["aluno"]
        usuario = get_user_model().objects.create_user(
            "aluno-ciencia", password="x")
        onboarding.completar(
            self.academia_a, "aluno", aluno.cod_aluno,
            {"nome": "MariaA", "ciencia_privacidade": "on"},
            usuario)
        self.assertEqual(ConsentimentoTitular.objects.count(), 1)
        # Salvar de novo sem o campo (desabilitado nao vai no
        # POST) funciona e nao duplica.
        onboarding.completar(
            self.academia_a, "aluno", aluno.cod_aluno,
            {"nome": "MariaA"}, usuario)
        onboarding.completar(
            self.academia_a, "aluno", aluno.cod_aluno,
            {"nome": "MariaA", "ciencia_privacidade": "on"},
            usuario)
        self.assertEqual(ConsentimentoTitular.objects.count(), 1)
        vigente = lgpd.ciencia_vigente(
            usuario_id=usuario.pk,
            academia_id=self.academia_a.pk, papel="aluno",
            cod_registro=aluno.cod_aluno)
        self.assertIsNotNone(vigente)
        # Versao nova dos textos: pede de novo.
        with override_settings(
                ERP_PRIVACIDADE_VERSAO="2099-01-01.1"):
            self.assertIsNone(lgpd.ciencia_vigente(
                usuario_id=usuario.pk,
                academia_id=self.academia_a.pk, papel="aluno",
                cod_registro=aluno.cod_aluno))
            with self.assertRaises(onboarding.ErroOnboarding):
                onboarding.completar(
                    self.academia_a, "aluno", aluno.cod_aluno,
                    {"nome": "MariaA"}, usuario)
            onboarding.completar(
                self.academia_a, "aluno", aluno.cod_aluno,
                {"nome": "MariaA",
                 "ciencia_privacidade": "on"}, usuario)
        self.assertEqual(ConsentimentoTitular.objects.count(), 2)


class CienciaModalTests(Fase6Base):
    def setUp(self):
        super().setUp()
        patcher = patch.object(base, "supabase", self.fake_tudo())
        patcher.start()
        self.addCleanup(patcher.stop)

    def _cliente(self, papel):
        registro = self.dados["a"][papel]
        usuario = get_user_model().objects.create_user(
            f"{papel}-modal-ciencia")
        registro.id_auth = usuario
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

    def test_modal_mostra_ciencia_dada_marcada_e_desabilitada(self):
        cliente, registro = self._cliente("instrutor")
        cliente.post(reverse("completar_cadastro"), {
            "nome": registro.nome,
            "ciencia_privacidade": "on",
        })
        resposta = cliente.get(
            reverse("dashboard_instrutor", kwargs={
                "cod_instrutor": registro.cod_instrutor})
            + "?cadastro=aberto")
        self.assertContains(
            resposta,
            'name="ciencia_privacidade" checked disabled')
        self.assertContains(resposta, "Você já deu ciência")
        self.assertContains(resposta, "Não precisa marcar de novo")
        self.assertEqual(ConsentimentoTitular.objects.count(), 1)
