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
# Conexao autorizada (OAuth marketplace): credenciais da aplicacao
# WayGym, nunca da academia. A academia autoriza no Mercado Pago e
# os tokens dela ficam cifrados no banco. Redirect precisa ser a
# URL estatica cadastrada na aplicacao; vazio deriva de ERP_BASE_URL.
MERCADO_PAGO_OAUTH_CLIENT_ID = os.environ.get(
    "MERCADO_PAGO_OAUTH_CLIENT_ID", "")
MERCADO_PAGO_OAUTH_CLIENT_SECRET = os.environ.get(
    "MERCADO_PAGO_OAUTH_CLIENT_SECRET", "")
MERCADO_PAGO_OAUTH_REDIRECT_URI = os.environ.get(
    "MERCADO_PAGO_OAUTH_REDIRECT_URI", "")
MERCADO_PAGO_OAUTH_AUTH_URL = os.environ.get(
    "MERCADO_PAGO_OAUTH_AUTH_URL",
    "https://auth.mercadopago.com/authorization")
MERCADO_PAGO_OAUTH_PKCE = os.environ.get(
    "MERCADO_PAGO_OAUTH_PKCE", "True") == "True"
MERCADO_PAGO_OAUTH_TEST_TOKEN = os.environ.get(
    "MERCADO_PAGO_OAUTH_TEST_TOKEN", "False") == "True"
# Stripe Connect (plataforma WayGym): academia autoriza e o
# dinheiro cai na conta Stripe dela.
STRIPE_CONNECT_CLIENT_ID = os.environ.get(
    "STRIPE_CONNECT_CLIENT_ID", "")
STRIPE_PLATFORM_SECRET_KEY = os.environ.get(
    "STRIPE_PLATFORM_SECRET_KEY", "")
# Link publico de download do app (APK/loja). O padrao e o
# link estavel da release do GitHub que o workflow APK Android
# atualiza a cada build: clicar no banner "Baixe o app" baixa
# o waygym.apk direto no celular. A variavel de ambiente pode
# trocar o link (loja, outro host) ou esvaziar para esconder
# o banner.
WAYGYM_APP_ANDROID_URL = os.environ.get(
    "WAYGYM_APP_ANDROID_URL",
    "https://github.com/jonathann353/ErpWay-system"
    "/releases/latest/download/waygym.apk").strip()
FIREBASE_SERVICE_ACCOUNT_JSON = os.environ.get(
    "FIREBASE_SERVICE_ACCOUNT_JSON", "")
WAYGYM_APP_IOS_URL = os.environ.get(
    "WAYGYM_APP_IOS_URL", "").strip()
# Versao mais nova do app ja publicada: o app compara com a
# instalada e avisa "nova versao disponivel" com botao Atualizar
# apontando para o link estavel. Subir junto com app/app.json a
# cada release; a variavel de ambiente pode corrigir sem deploy
# de codigo.
WAYGYM_APP_VERSAO_ATUAL = os.environ.get(
    "WAYGYM_APP_VERSAO_ATUAL", "1.0.28").strip()
# Runtime da versao atual (app/app.json runtimeVersion): so
# muda com parte nativa nova. Mesmo runtime no aparelho =
# atualizacao de tela/logica por dentro do app, nunca download
# de APK; runtime diferente = baixar o aplicativo atualizado.
WAYGYM_APP_RUNTIME_ATUAL = os.environ.get(
    "WAYGYM_APP_RUNTIME_ATUAL", "waygym-1").strip()
# Atualizacao dentro do app (OTA, protocolo expo-updates v1):
# o workflow pode publicar bundle/assets + manifesto na
# release fixa "app-ota" do GitHub e o servidor entrega o
# manifesto em /api/app/ota/manifest/. Sem manifesto na
# release (job OTA depende de copia manual do workflow), o
# servidor extrai bundle/assets do APK ja publicado e serve
# a atualizacao por dentro do mesmo jeito.
WAYGYM_OTA_MANIFEST_BASE_URL = os.environ.get(
    "WAYGYM_OTA_MANIFEST_BASE_URL",
    "https://github.com/jonathann353/ErpWay-system"
    "/releases/download/app-ota").strip().rstrip("/")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")


# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get("DJANGO_DEBUG", "False") == "True"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = [
    origem.strip()
    for origem in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origem.strip()
]

# Producao (B07): com DEBUG desligado, cookies so via HTTPS,
# HSTS e redirecionamento para HTTPS ligam por padrao. Local em
# HTTP continua funcionando com DJANGO_DEBUG=True; cada trava
# pode ser ajustada por ambiente sem tocar no codigo.
def _env_bool(nome, padrao):
    bruto = os.environ.get(nome)
    if bruto is None or bruto.strip() == "":
        return padrao
    return bruto.strip().lower() in {"1", "true", "yes", "on"}


_HTTPS = _env_bool("DJANGO_HTTPS", not DEBUG)
SESSION_COOKIE_SECURE = _env_bool("DJANGO_SESSION_COOKIE_SECURE", _HTTPS)
CSRF_COOKIE_SECURE = _env_bool("DJANGO_CSRF_COOKIE_SECURE", _HTTPS)
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = os.environ.get(
    "DJANGO_SESSION_COOKIE_SAMESITE", "Lax")
CSRF_COOKIE_SAMESITE = os.environ.get(
    "DJANGO_CSRF_COOKIE_SAMESITE", "Lax")
SECURE_SSL_REDIRECT = _env_bool("DJANGO_SECURE_SSL_REDIRECT", _HTTPS)
SECURE_HSTS_SECONDS = int(os.environ.get(
    "DJANGO_HSTS_SECONDS", "31536000" if _HTTPS else "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool(
    "DJANGO_HSTS_INCLUDE_SUBDOMAINS", _HTTPS)
SECURE_HSTS_PRELOAD = _env_bool("DJANGO_HSTS_PRELOAD", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = os.environ.get(
    "DJANGO_REFERRER_POLICY", "same-origin")
X_FRAME_OPTIONS = "DENY"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
# Atras de proxy reverso (Render e afins): so confia no cabecalho
# de protocolo quando o ambiente declara que ha proxy na frente.
TRUST_PROXY_HEADERS = _env_bool("DJANGO_TRUST_PROXY_HEADERS", False)
# S07: quantos proxies confiaveis ha na frente (Render = 1). O IP
# do cliente sai do X-Forwarded-For contando esses saltos de tras
# para frente; sem isso o rate limit ve o IP do proxy para todos.
PROXIES_CONFIAVEIS = max(0, int(os.environ.get(
    "DJANGO_PROXIES_CONFIAVEIS", "1")))
if TRUST_PROXY_HEADERS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = _env_bool("DJANGO_USE_X_FORWARDED_HOST", False)

# Sessao: expiracao e renovacao configuraveis. Padrao de 12 horas
# com renovacao a cada pedido (uso continuo nao cai no meio do
# expediente; sessao esquecida expira).
SESSION_COOKIE_AGE = int(os.environ.get(
    "DJANGO_SESSION_COOKIE_AGE", str(12 * 60 * 60)))
SESSION_SAVE_EVERY_REQUEST = _env_bool(
    "DJANGO_SESSION_SAVE_EVERY_REQUEST", True)
SESSION_EXPIRE_AT_BROWSER_CLOSE = _env_bool(
    "DJANGO_SESSION_EXPIRE_AT_BROWSER_CLOSE", False)
# C01: sessões no PostgreSQL erp (router + migration aluno.0014),
# nunca no SQLite efêmero. Pré-migration o backend degrada para
# cookie assinado com aviso em log, sem quebrar o login.
SESSION_ENGINE = "erpway.session_backend"

# Pacote 8: tetos de corpo/upload. Importacao aceita 2 MB e
# foto/logo 5 MB; acima disso o Django recusa antes da view.
DATA_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 200
DATA_UPLOAD_MAX_NUMBER_FILES = 4

# Cache compartilhado (B07): com REDIS_URL no ambiente, trava de
# forca bruta e rate limits valem para todos os workers. Sem
# Redis, o cache e por processo (declarado): producao com varios
# workers deve preencher REDIS_URL.
REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": os.environ.get("DJANGO_CACHE_KEY_PREFIX", "erpway"),
        }
    }
    CACHE_COMPARTILHADO = True
else:
    CACHES = {
        "default": {
            "BACKEND":
                "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "erpway-local",
        }
    }
    CACHE_COMPARTILHADO = False

# Chave que cifra o segredo TOTP do dono (B07). Somente no .env;
# sem ela, a ativacao do 2FA e recusada com motivo honesto.
ERP_2FA_ENCRYPTION_KEY = os.environ.get("ERP_2FA_ENCRYPTION_KEY", "")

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
    'aluno.dominios.core.middleware.CabecalhosSegurancaMiddleware',
    # Fase 6: estaticos de producao servidos pelo app com
    # compressao e cache, sem servidor separado.
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'aluno.dominios.core.middleware.SimpleUserMiddleware',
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
                'aluno.dominios.core.contexto_academia.estado_academia',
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

LANGUAGE_CODE = 'pt-br'

TIME_ZONE = 'America/Sao_Paulo'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = '/static/'
STATICFILES_DIRS = [os.path.join(BASE_DIR, 'static')]
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
# Fase 6: collectstatic comprime (gzip/brotli) e o WhiteNoise
# serve com cache longo; sem manifesto para o ambiente sem
# collectstatic (teste/local) nao quebrar a tag static.
STORAGES = {
    "default": {"BACKEND":
        "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND":
        "whitenoise.storage.CompressedStaticFilesStorage"},
}
WHITENOISE_MAX_AGE = int(os.environ.get(
    "DJANGO_STATIC_MAX_AGE", "31536000" if not DEBUG else "0"))


# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# Trava simples de forca bruta no login (janela em segundos).
# Com REDIS_URL o contador e compartilhado entre workers (B07);
# sem Redis, vale por processo.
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
# M03: tetos alem do par conta+IP (spraying distribuido, IP com
# muitas contas, teto global). Passado o teto vale atraso
# progressivo, nao tranca permanente da vitima.
LOGIN_MAX_TENTATIVAS_CONTA = int(os.environ.get(
    "DJANGO_LOGIN_MAX_TENTATIVAS_CONTA", "20"))
LOGIN_MAX_TENTATIVAS_IP = int(os.environ.get(
    "DJANGO_LOGIN_MAX_TENTATIVAS_IP", "50"))
LOGIN_MAX_TENTATIVAS_GLOBAL = int(os.environ.get(
    "DJANGO_LOGIN_MAX_TENTATIVAS_GLOBAL", "500"))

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
elif EMAIL_BACKEND in ("gmail_api", "gmail"):
    # HTTPS (443): caminho para host que bloqueia SMTP (Render free).
    EMAIL_BACKEND = "erpway.email_backends.GmailApiEmailBackend"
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
# Gmail API OAuth (somente nomes; valores no painel/.env local).
ERP_GMAIL_CLIENT_ID = os.environ.get("ERP_GMAIL_CLIENT_ID", "")
ERP_GMAIL_CLIENT_SECRET = os.environ.get("ERP_GMAIL_CLIENT_SECRET", "")
ERP_GMAIL_REFRESH_TOKEN = os.environ.get("ERP_GMAIL_REFRESH_TOKEN", "")
ERP_GMAIL_USER_ID = os.environ.get("ERP_GMAIL_USER_ID", "me")
ERP_BASE_URL = os.environ.get("ERP_BASE_URL", "").rstrip("/")

# Ambiente declarado (H08): desenvolvimento (padrao), teste,
# staging ou producao. Em staging/producao o boot falha fechado
# sem Redis compartilhado (2 workers) e sem ERP_BASE_URL https:
# melhor nao subir do que subir com rate limit por processo e
# link de convite http atras do proxy. So nomes na mensagem,
# nunca valores.
ERP_AMBIENTE = os.environ.get(
    "ERP_AMBIENTE", "desenvolvimento").strip().lower()
if ERP_AMBIENTE in {"staging", "producao"}:
    from django.core.exceptions import ImproperlyConfigured
    _faltando = []
    if not REDIS_URL:
        _faltando.append("REDIS_URL")
    if not ERP_BASE_URL.startswith("https://"):
        _faltando.append("ERP_BASE_URL (https)")
    if DEBUG:
        _faltando.append("DJANGO_DEBUG=False")
    if _faltando:
        raise ImproperlyConfigured(
            f"ERP_AMBIENTE={ERP_AMBIENTE} exige: "
            + ", ".join(_faltando))


# Logs operacionais sem payloads nem dados pessoais. O detalhe de uma
# falha fica no servidor; a tela recebe mensagens genericas.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "padrao": {"()": "erpway.log_format.FormatadorJson"},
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


# LGPD operacional (Fase 6): canal e versao dos textos por
# ambiente; sem contato configurado, a politica manda procurar
# a academia em vez de inventar um canal.
ERP_PRIVACIDADE_CONTATO_EMAIL = os.environ.get(
    "ERP_PRIVACIDADE_CONTATO_EMAIL", "")
ERP_CONTROLADOR_NOME = os.environ.get(
    "ERP_CONTROLADOR_NOME", "ERP Way")
ERP_PRIVACIDADE_VERSAO = os.environ.get(
    "ERP_PRIVACIDADE_VERSAO", "2026-12-23.1")
# Prazo operacional de resposta a solicitacao do titular. E
# configuracao do produto, nao promessa juridica: a revisao
# legal antes da venda confirma prazo, canal e responsavel.
ERP_LGPD_PRAZO_SOLICITACAO_DIAS = int(os.environ.get(
    "ERP_LGPD_PRAZO_SOLICITACAO_DIAS", "15"))
# Retencao (dias) do comando retencao_dados; expurgo so com
# flag explicita, auditoria nunca e apagada pelo comando.
ERP_RETENCAO_CONVITES_DIAS = int(os.environ.get(
    "ERP_RETENCAO_CONVITES_DIAS", "365"))
ERP_RETENCAO_NOTIFICACOES_DIAS = int(os.environ.get(
    "ERP_RETENCAO_NOTIFICACOES_DIAS", "180"))
ERP_RETENCAO_AUDITORIA_DIAS = int(os.environ.get(
    "ERP_RETENCAO_AUDITORIA_DIAS", "1825"))
ERP_RETENCAO_SOLICITACOES_DIAS = int(os.environ.get(
    "ERP_RETENCAO_SOLICITACOES_DIAS", "1825"))
ERP_RETENCAO_IMPORTACOES_DIAS = int(os.environ.get(
    "ERP_RETENCAO_IMPORTACOES_DIAS", "1825"))
ERP_RETENCAO_DISPOSITIVOS_DIAS = int(os.environ.get(
    "ERP_RETENCAO_DISPOSITIVOS_DIAS", "180"))
# Janela em que um step-up recente libera ação sensível.
ERP_VINCULO_DISPOSITIVO_ATIVO = _env_bool(
    "ERP_VINCULO_DISPOSITIVO_ATIVO", True)
ERP_STEP_UP_JANELA_SEGUNDOS = int(os.environ.get(
    "ERP_STEP_UP_JANELA_SEGUNDOS", str(15 * 60)))
