"""Configurações do Django controladas por variáveis de ambiente explícitas."""

from __future__ import annotations

import math
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE_DIR = Path(__file__).resolve().parents[2]


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"{name} must be true or false")


def env_int(name: str, default: int, *, minimum: int = 1) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
    if not math.isfinite(value) or value < minimum:
        raise RuntimeError(f"{name} must be at least {minimum}")
    return value


def env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number") from exc
    if not math.isfinite(value) or value < minimum:
        raise RuntimeError(f"{name} must be at least {minimum}")
    return value


def env_secret(name: str, default: str = "") -> str:
    file_name = os.getenv(f"{name}_FILE", "").strip()
    if file_name:
        try:
            return Path(file_name).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError(f"Unable to read {name}_FILE") from exc
    return os.getenv(name, default)


def postgres_database_config(raw_url: str) -> dict[str, object]:
    normalized = raw_url.strip().replace("postgresql+psycopg://", "postgresql://", 1)
    parsed = urlparse(normalized)
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not parsed.hostname
        or not parsed.path.lstrip("/")
    ):
        raise RuntimeError("DJANGO_DATABASE_URL must be a valid PostgreSQL URL")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname,
        "PORT": parsed.port or 5432,
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }


AUTO_PUBLISH_DOCUMENTS = env_bool("AUTO_PUBLISH_DOCUMENTS", False)
SECRET_KEY = env_secret("DJANGO_SECRET_KEY")
if len(SECRET_KEY.encode()) < 50:
    raise RuntimeError("DJANGO_SECRET_KEY must contain at least 50 bytes")

DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

INSTALLED_APPS = [
    "rag_tcc_django.admin_config.RagTccAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.postgres",
    "django.contrib.staticfiles",
    "rag_tcc_django.documents.apps.DocumentsConfig",
    "rag_tcc_django.rag.apps.RagConfig",
    "rag_tcc_django.channels.apps.ChannelsConfig",
    "rag_tcc_django.logs.apps.LogsConfig",
    "rag_tcc_django.evaluation.apps.EvaluationConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "rag_tcc_django.urls"
TEMPLATE_ROOT = Path(os.getenv("DJANGO_TEMPLATE_ROOT", str(BASE_DIR / "templates")))
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_ROOT],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]
WSGI_APPLICATION = "rag_tcc_django.wsgi.application"
ASGI_APPLICATION = "rag_tcc_django.asgi.application"

DATABASES = {
    "default": postgres_database_config(os.getenv("DJANGO_DATABASE_URL", ""))
}
database_password = env_secret("DJANGO_DATABASE_PASSWORD")
if database_password:
    DATABASES["default"]["PASSWORD"] = database_password

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
LANGUAGES = (("pt-br", "Português do Brasil"),)
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = Path(os.getenv("DJANGO_STATIC_ROOT", "/var/lib/rag-tcc-django/static"))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}
WHITENOISE_MAX_AGE = 31_536_000
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.getenv("DJANGO_MEDIA_ROOT", "/var/lib/rag-tcc-django/media"))
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
HTTPS_ENABLED = env_bool("DJANGO_HTTPS_ENABLED", False)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = HTTPS_ENABLED
SECURE_HSTS_SECONDS = 31_536_000 if HTTPS_ENABLED else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = HTTPS_ENABLED
SECURE_HSTS_PRELOAD = False
SESSION_COOKIE_SECURE = HTTPS_ENABLED
CSRF_COOKIE_SECURE = HTTPS_ENABLED

MAX_PDF_MEGABYTES = env_int("MAX_PDF_MEGABYTES", 20)
MAX_PDF_PAGES = env_int("MAX_PDF_PAGES", 200)
MINIMUM_USEFUL_CHARACTERS = env_int("MINIMUM_USEFUL_CHARACTERS", 100)
MINIMUM_USEFUL_WORDS = env_int("MINIMUM_USEFUL_WORDS", 20)
PARENT_CHUNK_TOKENS = env_int("PARENT_CHUNK_TOKENS", 1200)
CHILD_CHUNK_TOKENS = env_int("CHILD_CHUNK_TOKENS", 300)
CHUNK_OVERLAP_TOKENS = env_int("CHUNK_OVERLAP_TOKENS", 50, minimum=0)
if PARENT_CHUNK_TOKENS <= CHILD_CHUNK_TOKENS:
    raise RuntimeError("PARENT_CHUNK_TOKENS must exceed CHILD_CHUNK_TOKENS")
if CHILD_CHUNK_TOKENS <= CHUNK_OVERLAP_TOKENS:
    raise RuntimeError("CHILD_CHUNK_TOKENS must exceed CHUNK_OVERLAP_TOKENS")

OPENROUTER_API_KEY = env_secret("OPENROUTER_API_KEY")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_TIMEOUT_SECONDS = float(os.getenv("OPENROUTER_TIMEOUT_SECONDS", "55"))
CHAT_PROVIDER = os.getenv("CHAT_PROVIDER", "disabled")
CHAT_MODEL = os.getenv("CHAT_MODEL", "deepseek/deepseek-v4-flash-0731")
CHAT_TEMPERATURE = float(os.getenv("CHAT_TEMPERATURE", "0.1"))
CHAT_MAX_OUTPUT_TOKENS = env_int("CHAT_MAX_OUTPUT_TOKENS", 1600)
CHAT_REASONING_EFFORT = os.getenv("CHAT_REASONING_EFFORT", "none").strip().lower()
RAG_MAX_CLARIFICATIONS = env_int("RAG_MAX_CLARIFICATIONS", 2)
RAG_HISTORY_MAX_MESSAGES = env_int("RAG_HISTORY_MAX_MESSAGES", 6)
RAG_HISTORY_MAX_CHARS = env_int("RAG_HISTORY_MAX_CHARS", 4000)
if RAG_MAX_CLARIFICATIONS > 2:
    raise RuntimeError("RAG_MAX_CLARIFICATIONS must be at most 2")
if RAG_HISTORY_MAX_MESSAGES > 20:
    raise RuntimeError("RAG_HISTORY_MAX_MESSAGES must be at most 20")
if RAG_HISTORY_MAX_CHARS > 12_000:
    raise RuntimeError("RAG_HISTORY_MAX_CHARS must be at most 12000")
if CHAT_PROVIDER not in {"disabled", "fake", "openrouter"}:
    raise RuntimeError("CHAT_PROVIDER must be disabled, fake or openrouter")
if CHAT_REASONING_EFFORT not in {"none", "minimal", "low", "medium", "high", "xhigh", "max"}:
    raise RuntimeError(
        "CHAT_REASONING_EFFORT must be none, minimal, low, medium, high, xhigh or max"
    )
if CHAT_PROVIDER == "openrouter" and not OPENROUTER_API_KEY:
    raise RuntimeError("OPENROUTER_API_KEY is required for OpenRouter chat")
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "disabled")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nvidia/nemotron-3-embed-1b:free")
EMBEDDING_DIMENSION = env_int("EMBEDDING_DIMENSION", 2048)
EMBEDDING_INDEX_VERSION = os.getenv("EMBEDDING_INDEX_VERSION", "nemotron-2048-v1")
RETRIEVAL_TOP_K = env_int("RETRIEVAL_TOP_K", 10)
RETRIEVAL_MAX_PARENTS = env_int("RETRIEVAL_MAX_PARENTS", 4)
RETRIEVAL_LEXICAL_CONFIG = os.getenv("RETRIEVAL_LEXICAL_CONFIG", "portuguese").strip()
RETRIEVAL_RRF_K = env_int("RETRIEVAL_RRF_K", 60)
RETRIEVAL_SEMANTIC_WEIGHT = env_float("RETRIEVAL_SEMANTIC_WEIGHT", 1.0)
RETRIEVAL_LEXICAL_WEIGHT = env_float("RETRIEVAL_LEXICAL_WEIGHT", 1.0)
RETRIEVAL_CANDIDATE_FACTOR = env_int("RETRIEVAL_CANDIDATE_FACTOR", 4)
RETRIEVAL_MAX_CANDIDATES = env_int("RETRIEVAL_MAX_CANDIDATES", 80)
if not RETRIEVAL_LEXICAL_CONFIG.replace("_", "").isalnum():
    raise RuntimeError("RETRIEVAL_LEXICAL_CONFIG must be an identifier")
if RETRIEVAL_SEMANTIC_WEIGHT == 0 and RETRIEVAL_LEXICAL_WEIGHT == 0:
    raise RuntimeError("At least one retrieval weight must be positive")
if EMBEDDING_PROVIDER not in {"disabled", "fake", "openrouter"}:
    raise RuntimeError("EMBEDDING_PROVIDER must be disabled, fake or openrouter")
if EMBEDDING_DIMENSION != 2048:
    raise RuntimeError("The Django vector schema requires EMBEDDING_DIMENSION=2048")
if EMBEDDING_PROVIDER == "openrouter" and not OPENROUTER_API_KEY:
    raise RuntimeError("OPENROUTER_API_KEY is required for OpenRouter embeddings")
if AUTO_PUBLISH_DOCUMENTS and EMBEDDING_PROVIDER == "disabled":
    raise RuntimeError("AUTO_PUBLISH_DOCUMENTS requires an embedding provider")

CHATWOOT_BASE_URL = os.getenv("CHATWOOT_BASE_URL", "")
# Endereço do Chatwoot no navegador, para os links do painel (padrão: CHATWOOT_BASE_URL).
CHATWOOT_PUBLIC_URL = os.getenv("CHATWOOT_PUBLIC_URL", "").strip() or CHATWOOT_BASE_URL
CHATWOOT_ACCOUNT_ID = os.getenv("CHATWOOT_ACCOUNT_ID", "")
CHATWOOT_INBOX_ID = os.getenv("CHATWOOT_INBOX_ID", "")
CHATWOOT_AGENT_BOT_ID = os.getenv("CHATWOOT_AGENT_BOT_ID", "")
CHATWOOT_AGENT_BOT_ACCESS_TOKEN = env_secret("CHATWOOT_AGENT_BOT_ACCESS_TOKEN")
CHATWOOT_WEBHOOK_SECRET = env_secret("CHATWOOT_WEBHOOK_SECRET")
CHATWOOT_WEBHOOK_MAX_BYTES = env_int("CHATWOOT_WEBHOOK_MAX_BYTES", 1_048_576)
CHATWOOT_REPLAY_WINDOW_SECONDS = env_int("CHATWOOT_REPLAY_WINDOW_SECONDS", 300)
CHATWOOT_BOT_ENABLED = env_bool("CHATWOOT_BOT_ENABLED", False)
CHATWOOT_HUMAN_HANDOFF_ENABLED = env_bool("CHATWOOT_HUMAN_HANDOFF_ENABLED", True)
CHATWOOT_HANDOFF_TEAM_ID = os.getenv("CHATWOOT_HANDOFF_TEAM_ID", "").strip()
CHATWOOT_HANDOFF_LABEL = os.getenv(
    "CHATWOOT_HANDOFF_LABEL",
    "human_handoff",
).strip()
GENERAL_CTC_EMAIL = os.getenv("GENERAL_CTC_EMAIL", "sec-ctc@uem.br")
if CHATWOOT_HANDOFF_TEAM_ID:
    try:
        if int(CHATWOOT_HANDOFF_TEAM_ID) < 1:
            raise ValueError
    except ValueError as exc:
        raise RuntimeError("CHATWOOT_HANDOFF_TEAM_ID must be a positive integer") from exc
if not CHATWOOT_HANDOFF_LABEL or len(CHATWOOT_HANDOFF_LABEL) > 100:
    raise RuntimeError("CHATWOOT_HANDOFF_LABEL must contain between 1 and 100 characters")
if CHATWOOT_BOT_ENABLED:
    required_chatwoot = {
        "CHATWOOT_BASE_URL": CHATWOOT_BASE_URL,
        "CHATWOOT_ACCOUNT_ID": CHATWOOT_ACCOUNT_ID,
        "CHATWOOT_INBOX_ID": CHATWOOT_INBOX_ID,
        "CHATWOOT_AGENT_BOT_ID": CHATWOOT_AGENT_BOT_ID,
        "CHATWOOT_AGENT_BOT_ACCESS_TOKEN": CHATWOOT_AGENT_BOT_ACCESS_TOKEN,
        "CHATWOOT_WEBHOOK_SECRET": CHATWOOT_WEBHOOK_SECRET,
    }
    missing_chatwoot = [name for name, value in required_chatwoot.items() if not value]
    if missing_chatwoot:
        raise RuntimeError(f"Chatwoot bot requires: {', '.join(missing_chatwoot)}")
    if CHAT_PROVIDER == "disabled" or EMBEDDING_PROVIDER == "disabled":
        raise RuntimeError("Chatwoot bot requires chat and embedding providers")
    try:
        if int(CHATWOOT_AGENT_BOT_ID) < 1:
            raise ValueError
    except ValueError as exc:
        raise RuntimeError("CHATWOOT_AGENT_BOT_ID must be a positive integer") from exc
    try:
        if any(int(inbox_id) < 1 for inbox_id in CHATWOOT_INBOX_ID.split(",")):
            raise ValueError
    except ValueError as exc:
        raise RuntimeError(
            "CHATWOOT_INBOX_ID must list positive integers separated by commas"
        ) from exc

CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/2")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/3")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_TIME_LIMIT = env_int("CELERY_TASK_TIMEOUT_SECONDS", 60)
CELERY_TASK_SOFT_TIME_LIMIT = max(1, CELERY_TASK_TIME_LIMIT - 5)
CELERY_TASK_MAX_RETRIES = env_int("CELERY_TASK_MAX_RETRIES", 2, minimum=0)
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").strip().upper()
if LOG_LEVEL not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
    raise RuntimeError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "concise": {"format": "{levelname} {name} {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "concise"},
        "activity": {"class": "rag_tcc_django.logs.handlers.DatabaseLogHandler"},
    },
    "loggers": {
        "rag_tcc_django": {"handlers": ["activity"], "level": LOG_LEVEL, "propagate": True},
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
}

# Uma pergunta por tarefa, sem ampliar o limite do atendimento.
EVALUATION_QUESTION_TIME_LIMIT = env_int("EVALUATION_QUESTION_TIMEOUT_SECONDS", 360)
EVALUATION_QUESTION_SOFT_TIME_LIMIT = max(1, EVALUATION_QUESTION_TIME_LIMIT - 30)
EVALUATION_QUEUE_TIMEOUT_SECONDS = env_int("EVALUATION_QUEUE_TIMEOUT_SECONDS", 180)
EVALUATION_PAUSE_SECONDS = env_int("EVALUATION_PAUSE_SECONDS", 5, minimum=0)
PROVIDER_MAX_ATTEMPTS = env_int("PROVIDER_MAX_ATTEMPTS", 3)
PROVIDER_RETRY_BASE_SECONDS = env_float("PROVIDER_RETRY_BASE_SECONDS", 5)
PROVIDER_RETRY_BUDGET_SECONDS = env_float("PROVIDER_RETRY_BUDGET_SECONDS", 90)
CELERY_BEAT_SCHEDULE = {
    "reconcile-evaluations": {
        "task": "rag_tcc_django.evaluation.reconcile",
        "schedule": 30.0,
    },
}
