"""Tailwind compilado + CSP sem unsafe-eval (2026-12-27)."""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase

from aluno.dominios.core import middleware

BASE = Path(settings.BASE_DIR)


class CspSemEvalTest(TestCase):
    def test_csp_sem_unsafe_eval_e_com_nonce(self):
        resposta = self.client.get("/privacidade/")
        csp = resposta.headers.get("Content-Security-Policy", "")
        self.assertNotIn("unsafe-eval", csp)
        m = re.search(r"script-src [^;]*'nonce-([^']+)'", csp)
        self.assertIsNotNone(m, csp)
        # unsafe-inline so nos atributos, nunca liberando bloco.
        self.assertIn("script-src-attr 'unsafe-inline'", csp)
        self.assertIn("style-src-attr 'unsafe-inline'", csp)
        script_src = re.search(r"script-src ([^;]+);", csp).group(1)
        self.assertNotIn("unsafe-inline", script_src)

    def test_nonce_muda_a_cada_resposta(self):
        nonces = set()
        for _ in range(3):
            csp = self.client.get(
                "/privacidade/").headers["Content-Security-Policy"]
            nonces.add(re.search(r"'nonce-([^']+)'", csp).group(1))
        self.assertEqual(len(nonces), 3)


class InlineComNonceTest(SimpleTestCase):
    def test_todo_bloco_inline_tem_nonce(self):
        for template in (BASE / "templates").rglob("*.html"):
            texto = template.read_text()
            for tag in re.findall(r"<(?:script|style)\b[^>]*>", texto):
                if "src=" in tag:
                    continue
                self.assertIn('nonce="{{ csp_nonce }}"', tag,
                              f"{template}: {tag}")

    def test_sem_alpine_nem_tailwind_play(self):
        for template in (BASE / "templates").rglob("*.html"):
            texto = template.read_text()
            self.assertNotIn("alpinejs", texto, str(template))
            self.assertNotIn("x-data", texto, str(template))
            self.assertNotIn("tailwind-3.4.17.js", texto,
                             str(template))

    def test_build_do_css_reproduzivel_no_repo(self):
        config = (BASE / "tailwind.config.js").read_text()
        self.assertIn("./templates/**/*.html", config)
        pacote = (BASE / "package.json").read_text()
        self.assertIn('"tailwindcss": "3.4.17"', pacote)
        self.assertTrue((BASE / "package-lock.json").exists())
        entrada = (BASE / "static/css/tailwind.entrada.css").read_text()
        self.assertIn("@tailwind utilities;", entrada)
