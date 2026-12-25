"""Django settings. Every deploy-specific value comes from the environment (see .env.example)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

# MediaPipe / TFLite log to stderr on import
os.environ.setdefault('GLOG_minloglevel', '2')
os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('PYDANTIC_AI_NO_BANNER', '1')

import dj_database_url
import structlog
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from api.log_redaction import Scrubbed, sentry_event

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


def env_list(name: str, default: str = '') -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(',') if v.strip()]


def env_secret(name: str) -> str:
    """From the environment, or from the file named by ``<name>_FILE`` (Docker and Kubernetes secrets)."""
    if path := os.getenv(f'{name}_FILE'):
        return Path(path).read_text(encoding='utf-8').strip()
    return os.getenv(name, '').strip()


def env_required(name: str) -> str:
    value = env_secret(name)
    if not value:
        raise ImproperlyConfigured(f'{name} must be set (see .env.example)')
    return value


# --- core --------------------------------------------------------------------------
ENVIRONMENT = os.getenv('ENVIRONMENT', 'development')
APP_VERSION = os.getenv('APP_VERSION', '2.0.0')
DEBUG = env_bool('DEBUG', False)
SECRET_KEY = env_required('SECRET_KEY')
ALLOWED_HOSTS = env_list('ALLOWED_HOSTS', 'localhost,127.0.0.1')
#: Public origin of the web app. Used in invite links and e-mails.
APP_BASE_URL = os.getenv('APP_BASE_URL', 'http://localhost:5173').rstrip('/')
CORS_ALLOWED_ORIGINS = env_list('CORS_ALLOWED_ORIGINS', APP_BASE_URL)
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = sorted({APP_BASE_URL, *CORS_ALLOWED_ORIGINS})
#: Reverse proxies between the client and this process. Client IPs are read from X-Forwarded-For only when > 0.
NUM_PROXIES = int(os.getenv('NUM_PROXIES', '0'))
#: The same for django-allauth, which limits sign-ins, sign-ups and password letters per address.
ALLAUTH_TRUSTED_PROXY_COUNT = NUM_PROXIES

INSTALLED_APPS = [
    'daphne',
    'channels',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'allauth',
    'allauth.account',
    'allauth.headless',
    'rest_framework',
    'corsheaders',
    'django_structlog',
    'procrastinate.contrib.django',
    'accounts',
    'core',
    'hiring',
    'integrations',
    'proctoring',
    'api',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'api.request_log.RequestLog',
    'api.metrics.MetricsMiddleware',
    'api.private_responses.private_responses',
]

ROOT_URLCONF = 'config.urls'
ASGI_APPLICATION = 'config.asgi.application'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],          # the text of django-allauth's letters
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]

# --- transport security ------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
if env_bool('TRUST_PROXY_SSL_HEADER'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool('SECURE_SSL_REDIRECT', True)
    # Probes and scrapers reach the container over plain HTTP; redirecting them marks healthy replicas as down.
    SECURE_REDIRECT_EXEMPT = [r'^api/health/', r'^metrics$']
    # also when somebody else does the redirecting: what matters is how visitors reach the site
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT or APP_BASE_URL.startswith('https://')
    SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '31536000')) if SESSION_COOKIE_SECURE else 0
    # for the other names of the domain only when its owner says so
    SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_PRELOAD = env_bool('SECURE_HSTS_INCLUDE_SUBDOMAINS')

# --- database ----------------------------------------------------------------------
# PostgreSQL only: row locks, the job queue and the Liquibase changelog all depend on it.
DATABASES = {'default': dj_database_url.parse(env_required('DATABASE_URL'))}
if DATABASES['default']['ENGINE'] != 'django.db.backends.postgresql':
    raise ImproperlyConfigured('DATABASE_URL must point to PostgreSQL')
# With a replicated database list every node here ("db1:5432,db2:5432"). Connections go to whichever is primary, so a
# failover needs no configuration change.
if _hosts := [h.rpartition(':') if ':' in h else (h, ':', '5432') for h in env_list('DATABASE_HOSTS')]:
    DATABASES['default'] |= {'HOST': ','.join(h for h, _, _ in _hosts), 'PORT': ','.join(p for _, _, p in _hosts)}
    DATABASES['default'].setdefault('OPTIONS', {})['target_session_attrs'] = 'read-write'
DATABASES['default']['CONN_HEALTH_CHECKS'] = True      # a pooled connection to a dead primary is replaced, not used
DATABASES['default']['CONN_MAX_AGE'] = 0      # required with the pool, and advised by Django under ASGI
DATABASES['default'].setdefault('OPTIONS', {}).update({
    'connect_timeout': 4,
    # for the servers and the worker; a single command would only wait for the pool's threads when it ends
    'pool': (Path(sys.argv[0]).name != 'manage.py' or 'procrastinate' in sys.argv) and {
        'min_size': int(os.getenv('DB_POOL_MIN', '2')), 'max_size': int(os.getenv('DB_POOL_MAX', '16')), 'timeout': 10, 'max_lifetime': 1800},
    'options': f"-c statement_timeout={int(os.getenv('DB_STATEMENT_TIMEOUT_MS', '30000'))}",
})
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Liquibase owns the schema (db/changelog). `None` tells Django these apps have no migrations, so `manage.py migrate`
# creates no tables and only runs post_migrate (content types and permissions). `manage.py schema_check` finds drift.
MIGRATION_MODULES = {label: None for label in (
    'auth', 'contenttypes', 'sessions', 'account', 'procrastinate', 'accounts', 'core', 'hiring', 'integrations', 'proctoring')}

# --- redis (optional) / cache / channel layer --------------------------------------
REDIS_URL = os.getenv('REDIS_URL', '')
if REDIS_URL:
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.redis.RedisCache', 'LOCATION': REDIS_URL}}
    CHANNEL_LAYERS = {'default': {'BACKEND': 'channels_redis.core.RedisChannelLayer',
                                  'CONFIG': {'hosts': [REDIS_URL], 'capacity': 1000, 'expiry': 60}}}
else:
    # The cache must be shared between processes or rate limits multiply by the number of workers.
    # Django's own limit is 300 entries: a stranger could push out the counters of failed sign-ins.
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.db.DatabaseCache', 'LOCATION': 'django_cache', 'OPTIONS': {'MAX_ENTRIES': 500_000}}}
    # In-process only. Sockets also poll session state, so multi-process correctness does not depend on this layer.
    CHANNEL_LAYERS = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}

# --- files -------------------------------------------------------------------------
MEDIA_ROOT = Path(os.getenv('MEDIA_ROOT') or BASE_DIR / 'media')
MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
}
if os.getenv('S3_BUCKET'):
    STORAGES['default'] = {'BACKEND': 'storages.backends.s3.S3Storage', 'OPTIONS': {
        'bucket_name': os.environ['S3_BUCKET'], 'region_name': os.getenv('AWS_REGION') or None,
        'endpoint_url': os.getenv('S3_ENDPOINT_URL') or None, 'default_acl': None, 'querystring_auth': True,
        'querystring_expire': 600, 'object_parameters': {'ServerSideEncryption': 'AES256'}}}
FILE_UPLOAD_MAX_MEMORY_SIZE = DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
MAX_RESUME_SIZE_MB = int(os.getenv('MAX_RESUME_SIZE_MB', '10'))

# --- authentication ----------------------------------------------------------------
AUTHENTICATION_BACKENDS = ['django.contrib.auth.backends.ModelBackend',
                           'allauth.account.auth_backends.AuthenticationBackend']
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# --- e-mail (optional; without it invite links are copied by hand) -------------------
EMAIL_HOST = os.getenv('EMAIL_HOST', '')
EMAIL_ENABLED = bool(EMAIL_HOST)
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = env_bool('EMAIL_USE_TLS', True)
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER or 'no-reply@localhost')
# A developer's computer without a mail server: letters become files, and the reset page shows its own link (accounts/test_mail.py).
TEST_MAIL = DEBUG and not EMAIL_ENABLED
EMAIL_FILE_PATH = BASE_DIR / 'outbox'
EMAIL_BACKEND = f"django.core.mail.backends.{'filebased' if TEST_MAIL else 'smtp'}.EmailBackend"

ACCOUNT_LOGIN_METHODS = {'email'}
ACCOUNT_REAUTHENTICATION_TIMEOUT = 15 * 60               # changing keys or access after this asks for the password again
# The password can be reset through an address, so a borrowed session must not be able to add one: one address per account, and
# changes to the account ask for the password again as well.
ACCOUNT_MAX_EMAIL_ADDRESSES = 1
ACCOUNT_REAUTHENTICATION_REQUIRED = True
ACCOUNT_SIGNUP_FIELDS = ['email*', 'password1*']
ACCOUNT_EMAIL_VERIFICATION = 'mandatory' if EMAIL_ENABLED else 'none'
ACCOUNT_EMAIL_NOTIFICATIONS = EMAIL_ENABLED
ACCOUNT_EMAIL_SUBJECT_PREFIX = 'AI Voice Interview: '
HEADLESS_ONLY = True
HEADLESS_CLIENTS = ('browser',)
HEADLESS_FRONTEND_URLS = {
    'account_confirm_email': f'{APP_BASE_URL}/verify-email/{{key}}',
    'account_reset_password': f'{APP_BASE_URL}/forgot-password',
    'account_reset_password_from_key': f'{APP_BASE_URL}/reset-password/{{key}}',
    'account_signup': f'{APP_BASE_URL}/signup',
}

# --- REST --------------------------------------------------------------------------
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['accounts.auth.ApiKeyAuthentication',
                                       'rest_framework.authentication.SessionAuthentication'],
    # Closed by default: a view that forgets its permissions is not public.
    'DEFAULT_PERMISSION_CLASSES': ['accounts.auth.HasTenant'],
    'DEFAULT_PARSER_CLASSES': ['rest_framework.parsers.JSONParser', 'rest_framework.parsers.MultiPartParser'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'DEFAULT_THROTTLE_CLASSES': ['api.throttling.PrincipalThrottle'],
    'DEFAULT_THROTTLE_RATES': {
        'anon': os.getenv('RATE_ANON', '120/min'), 'principal': os.getenv('RATE_PRINCIPAL', '600/min'),
        'upload': os.getenv('RATE_UPLOAD', '60/hour'), 'ai': os.getenv('RATE_AI', '30/hour'),
        'invite': os.getenv('RATE_INVITE', '300/hour'), 'preflight': os.getenv('RATE_PREFLIGHT', '120/hour'),
    },
    'NUM_PROXIES': NUM_PROXIES,
    'DEFAULT_PAGINATION_CLASS': 'api.pagination.Pages',
    'PAGE_SIZE': 25,
    'EXCEPTION_HANDLER': 'api.exceptions.custom_exception_handler',
}

# --- interviews ------------------------------------------------------------------------
# There are no AI keys here on purpose: every organisation brings its own (accounts.AiKey, llm/providers.py).
VOICE_CONNECT_TIMEOUT_S = float(os.getenv('VOICE_CONNECT_TIMEOUT_S', '15'))
VOICE_MAX_RETRIES = int(os.getenv('VOICE_MAX_RETRIES', '4'))
LLM_TIMEOUT_S = float(os.getenv('LLM_TIMEOUT_S', '60'))
#: Master key for what customers store (accounts/encryption.py). Of its own, so that a leaked SECRET_KEY does not open their keys.
STORED_SECRETS_KEY = env_secret('STORED_SECRETS_KEY')
STORED_SECRETS_PREVIOUS = [v for v in env_secret('STORED_SECRETS_PREVIOUS').split(',') if v]
if not DEBUG and (len(STORED_SECRETS_KEY) < 32 or STORED_SECRETS_KEY == SECRET_KEY):
    raise ImproperlyConfigured('STORED_SECRETS_KEY must be set, at least 32 characters long and different from SECRET_KEY')
if not STORED_SECRETS_KEY:                  # only on a developer's machine
    STORED_SECRETS_KEY = SECRET_KEY
MAX_CONCURRENT_INTERVIEWS = int(os.getenv('MAX_CONCURRENT_INTERVIEWS', '20'))     # sockets per process
INTERVIEW_HARD_LIMIT_EXTRA_MINUTES = int(os.getenv('INTERVIEW_HARD_LIMIT_EXTRA_MINUTES', '5'))
RECORDING_ENABLED = env_bool('RECORDING_ENABLED', True)

# --- proctoring (docs/ARCHITECTURE.md) -----------------------------------------------
PROCTOR = {
    'MODEL_DIR': Path(os.getenv('PROCTOR_MODEL_DIR') or BASE_DIR / 'models'),
    'POOL_SIZE': int(os.getenv('PROCTOR_POOL_SIZE') or max(2, min(4, (os.cpu_count() or 4) // 2))),
    'ENABLE_OBJECTS': env_bool('PROCTOR_ENABLE_OBJECTS', True),
    # Off: the only free face model with a commercial licence is from 2021 (docs/COMPLIANCE.md). Also switches the ID document check.
    'ENABLE_IDENTITY': env_bool('PROCTOR_ENABLE_IDENTITY', False),
    'ENABLE_LIVENESS': env_bool('PROCTOR_ENABLE_LIVENESS', True),
    'DEFAULT_POLICY': os.getenv('PROCTOR_DEFAULT_POLICY', 'standard'),
    'TOKEN_SECRET': os.getenv('PROCTOR_TOKEN_SECRET') or SECRET_KEY,
    'TOKEN_TTL_S': int(os.getenv('PROCTOR_TOKEN_TTL_S', str(4 * 3600))),
    'MAX_FRAME_BYTES': int(os.getenv('PROCTOR_MAX_FRAME_BYTES', '300000')),
    'MAX_FRAME_RATE_HZ': float(os.getenv('PROCTOR_MAX_FRAME_RATE_HZ', '6')),
    'MAX_WS_MESSAGE_BYTES': int(os.getenv('PROCTOR_MAX_WS_MESSAGE_BYTES', '400000')),
    'EVIDENCE_RETENTION_DAYS': int(os.getenv('PROCTOR_EVIDENCE_RETENTION_DAYS', '30')),
    'SESSION_RETENTION_DAYS': int(os.getenv('PROCTOR_SESSION_RETENTION_DAYS', '90')),
    'CONSENT_VERSION': os.getenv('PROCTOR_CONSENT_VERSION', '2026-12-25'),
    'WEBHOOK_TIMEOUT_S': float(os.getenv('PROCTOR_WEBHOOK_TIMEOUT_S', '8')),
    'WEBHOOK_MAX_ATTEMPTS': int(os.getenv('PROCTOR_WEBHOOK_MAX_ATTEMPTS', '8')),
}

# --- background jobs -----------------------------------------------------------------
PROCRASTINATE_IMPORT_PATHS = ['accounts.tasks', 'proctoring.tasks', 'hiring.tasks', 'integrations.tasks']

# --- observability -------------------------------------------------------------------
METRICS_TOKEN = os.getenv('METRICS_TOKEN', '')          # bearer token for /metrics; empty = loopback only
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO')
_shared = [structlog.contextvars.merge_contextvars, structlog.processors.TimeStamper(fmt='iso', utc=True),
           structlog.stdlib.add_logger_name, structlog.stdlib.add_log_level]
LOGGING = {
    'version': 1, 'disable_existing_loggers': False,
    'formatters': {'main': {
        '()': structlog.stdlib.ProcessorFormatter,
        'processors': [structlog.stdlib.ProcessorFormatter.remove_processors_meta]
        + ([Scrubbed(structlog.dev.ConsoleRenderer(colors=False))] if DEBUG
           else [structlog.processors.format_exc_info, Scrubbed(structlog.processors.JSONRenderer())]),
        'foreign_pre_chain': _shared}},
    'handlers': {'console': {'class': 'logging.StreamHandler', 'formatter': 'main'}},
    'root': {'handlers': ['console'], 'level': LOG_LEVEL},
    # without its own console handler, which would print addresses past the filter above
    'loggers': {'django': {'handlers': [], 'level': 'INFO', 'propagate': True},
                'httpx': {'level': 'WARNING'}, 'httpx2': {'level': 'WARNING'}, 'google_genai': {'level': 'WARNING'},
                'procrastinate': {'level': 'WARNING'}, 'websockets': {'level': 'WARNING'}, 'openai': {'level': 'WARNING'},
                'httpcore': {'level': 'WARNING'}},
}
structlog.configure(
    processors=[structlog.stdlib.filter_by_level, *_shared, structlog.stdlib.PositionalArgumentsFormatter(),
                structlog.processors.StackInfoRenderer(), structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
    logger_factory=structlog.stdlib.LoggerFactory(), cache_logger_on_first_use=True)

if os.getenv('SENTRY_DSN'):
    import sentry_sdk
    sentry_sdk.init(dsn=os.environ['SENTRY_DSN'], environment=ENVIRONMENT, release=APP_VERSION,
                    traces_sample_rate=float(os.getenv('SENTRY_TRACES_SAMPLE_RATE', '0.05')), send_default_pii=False,
                    # variables in a traceback can hold a customer's key or a candidate's words
                    include_local_variables=False, max_request_body_size='never', before_send=sentry_event, before_send_transaction=sentry_event)

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True
