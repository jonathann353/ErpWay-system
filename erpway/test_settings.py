"""Settings somente para testes automatizados.

Nao usa credenciais nem servicos reais: os testes substituem Supabase,
Mercado Pago por mocks. Rode com:
    python manage.py test --settings=erpway.test_settings
"""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret")
os.environ.setdefault("DJANGO_DEBUG", "False")
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "testserver,127.0.0.1,localhost")
os.environ.setdefault("MERCADO_PAGO_ACCESS_TOKEN", "TEST-test-only")
os.environ.setdefault("MERCADO_PAGO_PUBLIC_KEY", "TEST-test-only")
os.environ.setdefault("MERCADO_PAGO_WEBHOOK_SECRET", "test-webhook-secret")
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-only")

from .settings import *  # noqa: F401,F403,E402

DEBUG = False
ALLOWED_HOSTS = ["testserver", "127.0.0.1", "localhost"]

# E-mail de convite nasce nao configurado nos testes (envio
# pendente honesto); quem prova o envio liga o backend em memoria
# com override_settings. Nenhum e-mail real sai da suite.
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = ""
EMAIL_HOST_USER = ""
EMAIL_HOST_PASSWORD = ""
DEFAULT_FROM_EMAIL = ""
ERP_BASE_URL = ""
ERP_AMBIENTE = "teste"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"

# Testes nunca usam o PostgreSQL real, mesmo se o .env local tiver as
# variaveis ERP_DB_* preenchidas.
DATABASES.pop("erp", None)
ERP_ORM_CONFIGURADO = False

# Sem o alias erp, o router bloquearia a criacao das tabelas da
# plataforma ate no banco de teste. Nos testes ele sai de cena e as
# tabelas nascem no SQLite efemero; o comportamento do router e
# provado por testes unitarios proprios.
DATABASE_ROUTERS = []

# Testes rodam em HTTP: as travas de producao (B07) sao provadas
# por testes proprios com ambiente simulado, nao no cliente HTTP.
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0
ERP_2FA_ENCRYPTION_KEY = "chave-de-teste-2fa"

# Suite legada monta sessao manual sem passar pelo login; o gate
# de dispositivo e provado ligado nos testes do Pacote 7.
ERP_VINCULO_DISPOSITIVO_ATIVO = False
