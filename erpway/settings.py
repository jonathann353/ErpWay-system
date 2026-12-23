import os
from pathlib import Path
from dotenv import load_dotenv

from .database import montar_configuracao_banco_erp

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

MERCADO_PAGO_ACCESS_TOKEN = os.environ.get("MERCADO_PAGO_ACCESS_TOKEN", "")
MERCADO_PAGO_PUBLIC_KEY = os.environ.get("MERCADO_PAGO_PUBLIC_KEY", "")
MERCADO_PAGO_WEBHOOK_SECRET = os.environ.get("MERCADO_PAGO_WEBHOOK_SECRET", "")
MERCADO_PAGO_NOTIFICATION_URL = os.environ.get("MERCADO_PAGO_NOTIFICATION_URL", "")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
API_FLASK_KEY = os.environ.get("API_FLASK_KEY", "")


# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get("DJANGO_DEBUG", "False") == "True"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = []

# Tunel de desenvolvimento (ngrok): so libera os dominios do tunel quando
# DJANGO_ALLOW_TUNNEL=1 estiver no ambiente local. Sem a variavel, nada muda
# e a producao continua fechada apenas nos hosts configurados acima.
if os.environ.get("DJANGO_ALLOW_TUNNEL", "").strip().lower() in {"1", "true", "yes", "on"}:
    ALLOWED_HOSTS += [".ngrok-free.app", ".ngrok.app"]
    CSRF_TRUSTED_ORIGINS += ["https://*.ngrok-free.app", "https://*.ngrok.app"]

# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'aluno',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'aluno.middleware.SimpleUserMiddleware',
]

ROOT_URLCONF = 'erpway.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'aluno.contexto_academia.estado_academia',
            ],
        },
    },
]

WSGI_APPLICATION = 'erpway.wsgi.application'


# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

# Fase 1: PostgreSQL do ERP no alias separado ``erp``. Ele so entra
# quando ERP_DB_HOST/NAME/USER/PASSWORD estao preenchidos no ambiente.
# Sem isso, nada muda: telas, sessoes e testes seguem no caminho atual.
# Leituras ERP-only usam o alias via aluno/leituras_orm.py.
_configuracao_banco_erp = montar_configuracao_banco_erp(os.environ)
ERP_ORM_CONFIGURADO = _configuracao_banco_erp is not None
if ERP_ORM_CONFIGURADO:
    DATABASES['erp'] = _configuracao_banco_erp

# Tabelas novas da plataforma (academia, configuracao, flags,
# convite, auditoria) vivem no alias erp e nunca nascem no SQLite
# local; o restante segue como esta (docs/fase1/plataforma-router-models.md).
DATABASE_ROUTERS = ['erpway.database_router.PlataformaRouter']

# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = 'static/'
STATICFILES_DIRS = [os.path.join(BASE_DIR, 'static')]
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')


# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# Trava simples de forca bruta no login (janela em segundos).
# O cache padrao e por processo; em producao com varios workers,
# trocar por cache compartilhado (Redis/banco) na Fase 6.
# Dono da plataforma: papel separado do admin da academia. So os
# usernames desta allowlist (separados por virgula, somente no .env
# local) entram em /dono/. Vazia = ninguem entra (fail closed).
# is_superuser/is_staff nao concedem esse papel.
PLATFORM_OWNER_USERNAMES = tuple(
    nome.strip()
    for nome in os.environ.get("ERP_PLATFORM_OWNER_USERNAMES", "").split(",")
    if nome.strip()
)

LOGIN_MAX_TENTATIVAS = int(os.environ.get("DJANGO_LOGIN_MAX_TENTATIVAS", "5"))
LOGIN_JANELA_SEGUNDOS = int(os.environ.get("DJANGO_LOGIN_JANELA_SEGUNDOS", "900"))

LOGIN_REDIRECT_URL = '/aluno/'
LOGOUT_URL = 'accounts/login/'

# E-mail do convite de primeiro acesso (SMTP por ambiente).
# Sem ERP_EMAIL_HOST/ERP_EMAIL_FROM preenchidos, o convite fica
# "envio pendente" com o motivo na area do dono -- o sistema nunca
# finge que enviou. ERP_EMAIL_BACKEND=console so para teste local:
# o link (com o token) aparece no terminal, nunca em producao.
# ERP_BASE_URL fixa a base publica do link; vazio usa o host do
# pedido do dono (conferido por ALLOWED_HOSTS).
EMAIL_BACKEND = os.environ.get(
    "ERP_EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend")
if EMAIL_BACKEND in ("console", "locmem"):
    EMAIL_BACKEND = f"django.core.mail.backends.{EMAIL_BACKEND}.EmailBackend"
EMAIL_HOST = os.environ.get("ERP_EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("ERP_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("ERP_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("ERP_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("ERP_EMAIL_USE_TLS", "1").strip().lower() \
    in {"1", "true", "yes", "on"}
EMAIL_USE_SSL = os.environ.get("ERP_EMAIL_USE_SSL", "0").strip().lower() \
    in {"1", "true", "yes", "on"}
EMAIL_TIMEOUT = int(os.environ.get("ERP_EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.environ.get("ERP_EMAIL_FROM", "")
ERP_BASE_URL = os.environ.get("ERP_BASE_URL", "").rstrip("/")


# Logs operacionais sem payloads nem dados pessoais. O detalhe de uma
# falha fica no servidor; a tela recebe mensagens genericas.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "padrao": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "padrao"},
    },
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "aluno": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "httpx": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "httpcore": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "hpack": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
