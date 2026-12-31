import sys
import threading

from django.apps import AppConfig


class AlunoConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'aluno'

    def ready(self):
        # Aquece o cache da atualizacao dentro do app (OTA
        # extraido do APK publicado) em segundo plano na
        # subida do servidor: a primeira abertura do app ja
        # encontra o manifesto pronto, sem esperar o download
        # do APK na hora da checagem. So no servidor de verdade
        # (gunicorn/runserver), nunca em teste/migration.
        comando = sys.argv[0] if sys.argv else ''
        if 'gunicorn' not in comando and 'runserver' not in sys.argv:
            return

        def aquecer():
            try:
                from .dominios.app.views import _ota_do_apk_publicado
                _ota_do_apk_publicado()
            except Exception:
                pass

        threading.Thread(target=aquecer, daemon=True).start()
