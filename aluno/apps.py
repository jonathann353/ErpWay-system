from django.apps import AppConfig


class AlunoConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'aluno'

    # Sem aquecimento em thread no ready(): importar as views
    # do app em segundo plano durante a subida corre com o
    # carregamento das URLs da primeira requisicao e os dois
    # imports se cruzam no meio (core.base parcialmente
    # inicializado, sem FUSO_SP), derrubando ate o /healthz/
    # (deploy de 31/12/2026). A extracao do OTA do APK
    # publicado e preguicosa, com trava e cache, na primeira
    # checagem de atualizacao do app.
