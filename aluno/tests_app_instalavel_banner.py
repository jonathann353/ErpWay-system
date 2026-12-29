"""App instalavel (APK via GitHub Actions) e banner na web."""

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

    def test_workflow_gera_apk_direto_sem_expo(self):
        workflow = (
            RAIZ / "docs/apk-android-workflow.yml").read_text()
        self.assertIn("workflow_dispatch", workflow)
        self.assertIn(
            "EXPO_PUBLIC_API_URL: https://erpway-staging.onrender.com",
            workflow)
        self.assertIn("expo prebuild --platform android", workflow)
        self.assertIn("assembleRelease", workflow)
        self.assertIn("actions/upload-artifact@v4", workflow)
        self.assertIn("name: waygym-apk", workflow)
        self.assertNotIn("eas build", workflow)
        self.assertNotIn("expo.dev", workflow)
        # O passo setup-android/SDK 37 derrubou o build #4 em
        # 41s; o runner ja traz o SDK e o Gradle baixa o resto.
        self.assertNotIn("android-actions/setup-android", workflow)
        self.assertNotIn("platforms;android-37", workflow)

    def test_workflow_publica_release_link_estavel(self):
        workflow = (
            RAIZ / "docs/apk-android-workflow.yml").read_text()
        self.assertIn("contents: write", workflow)
        self.assertIn("gh release create app-android", workflow)
        self.assertIn(
            "gh release upload app-android waygym.apk --clobber",
            workflow)
        self.assertIn("--latest", workflow)

    def test_link_padrao_e_release_estavel(self):
        texto = (RAIZ / "erpway/settings.py").read_text()
        self.assertIn(
            "releases/latest/download/waygym.apk", texto)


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
        WAYGYM_APP_ANDROID_URL=(
            "https://github.com/jonathann353/ErpWay-system"
            "/releases/latest/download/waygym.apk"),
        WAYGYM_APP_IOS_URL="")
    def test_banner_baixa_direto_do_link_estavel(self):
        html = render_to_string(
            "banner_app.html", self._contexto())
        self.assertIn(
            "releases/latest/download/waygym.apk", html)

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
