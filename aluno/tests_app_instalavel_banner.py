"""App instalavel (EAS/APK) e banner Baixe o app na web."""

import json
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings

from aluno.dominios.core.contexto_academia import estado_academia

RAIZ = Path(settings.BASE_DIR)


class AppInstalavelTests(SimpleTestCase):
    def test_eas_preview_gera_apk_no_staging(self):
        eas = json.loads((RAIZ / "app/eas.json").read_text())
        preview = eas["build"]["preview"]
        self.assertEqual(preview["distribution"], "internal")
        self.assertEqual(preview["android"]["buildType"], "apk")
        self.assertEqual(
            preview["env"]["EXPO_PUBLIC_API_URL"],
            "https://erpway-staging.onrender.com")
        self.assertEqual(
            eas["build"]["production"]["android"]["buildType"],
            "app-bundle")

    def test_app_json_pacote_e_versoes(self):
        expo = json.loads((RAIZ / "app/app.json").read_text())["expo"]
        self.assertEqual(
            expo["android"]["package"], "br.com.gestaoway.waygym")
        self.assertGreaterEqual(expo["android"]["versionCode"], 1)
        self.assertTrue(expo["ios"]["buildNumber"])

    def test_scripts_de_build(self):
        scripts = json.loads(
            (RAIZ / "app/package.json").read_text())["scripts"]
        self.assertIn("--profile preview", scripts["build:apk"])
        self.assertIn("--profile production", scripts["build:loja"])


class BannerAppTests(SimpleTestCase):
    def _contexto(self):
        request = RequestFactory().get("/")
        request.session = {}
        return estado_academia(request)

    @override_settings(
        WAYGYM_APP_ANDROID_URL="https://exemplo.com/waygym.apk",
        WAYGYM_APP_IOS_URL="")
    def test_banner_aparece_com_link_configurado(self):
        html = render_to_string(
            "banner_app.html", self._contexto())
        self.assertIn("Baixe o app WayGym", html)
        self.assertIn("https://exemplo.com/waygym.apk", html)
        self.assertIn("banner-app.js", html)

    @override_settings(
        WAYGYM_APP_ANDROID_URL="", WAYGYM_APP_IOS_URL="")
    def test_sem_link_sem_banner(self):
        html = render_to_string(
            "banner_app.html", self._contexto())
        self.assertNotIn("Baixe o app", html)

    def test_banner_nas_telas_principais(self):
        for tela in ("accounts/login.html", "aluno/perfil.html",
                     "instrutor/dashboard.html",
                     "aluno/dashboard.html"):
            texto = (RAIZ / "templates" / tela).read_text()
            self.assertIn("banner_app.html", texto, tela)
