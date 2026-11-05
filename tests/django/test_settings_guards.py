from __future__ import annotations

import json
import os
import subprocess
import sys

VALID_DATABASE_URL = "postgresql://check@database.invalid/check"
VALID_SECRET_KEY = "settings-check-" + ("x" * 64)


def run_settings_import(
    code: str = "import rag_tcc_django.settings",
    **updates: str,
) -> subprocess.CompletedProcess[str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(
            (
                "APP_ENV",
                "AUTO_PUBLISH_DOCUMENTS",
                "CELERY_",
                "CHAT_",
                "CHATWOOT_",
                "DJANGO_",
                "EMBEDDING_",
                "LOG_LEVEL",
                "OPENROUTER_",
            )
        )
    }
    environment.update(
        {
            "DJANGO_DATABASE_URL": VALID_DATABASE_URL,
            "DJANGO_SECRET_KEY": VALID_SECRET_KEY,
        }
    )
    environment.update(updates)
    return subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        env=environment,
        text=True,
    )


def test_settings_accept_only_postgresql() -> None:
    accepted = run_settings_import()
    rejected = run_settings_import(DJANGO_DATABASE_URL="sqlite:////tmp/unsupported.sqlite3")

    assert accepted.returncode == 0, accepted.stderr
    assert rejected.returncode != 0
    assert "must be a valid PostgreSQL URL" in rejected.stderr


def test_settings_require_database_url_and_strong_secret() -> None:
    missing_database = run_settings_import(DJANGO_DATABASE_URL="")
    short_secret = run_settings_import(DJANGO_SECRET_KEY="short")

    assert missing_database.returncode != 0
    assert "must be a valid PostgreSQL URL" in missing_database.stderr
    assert short_secret.returncode != 0
    assert "must contain at least 50 bytes" in short_secret.stderr


def test_https_behavior_is_controlled_by_one_explicit_flag() -> None:
    code = """
import json
from rag_tcc_django import settings
print(json.dumps({
    'csrf': settings.CSRF_COOKIE_SECURE,
    'hsts': settings.SECURE_HSTS_SECONDS,
    'redirect': settings.SECURE_SSL_REDIRECT,
    'session': settings.SESSION_COOKIE_SECURE,
}))
"""
    disabled = run_settings_import(code, DJANGO_HTTPS_ENABLED="false")
    enabled = run_settings_import(code, DJANGO_HTTPS_ENABLED="true")

    assert disabled.returncode == 0, disabled.stderr
    assert json.loads(disabled.stdout) == {
        "csrf": False,
        "hsts": 0,
        "redirect": False,
        "session": False,
    }
    assert enabled.returncode == 0, enabled.stderr
    assert json.loads(enabled.stdout) == {
        "csrf": True,
        "hsts": 31_536_000,
        "redirect": True,
        "session": True,
    }


def test_debug_and_logging_are_explicit_and_independent() -> None:
    code = """
import json
from rag_tcc_django import settings
print(json.dumps({
    'debug': settings.DEBUG,
    'log_level': settings.LOG_LEVEL,
    'has_app_env': hasattr(settings, 'APP_ENV'),
}))
"""
    result = run_settings_import(code, DJANGO_DEBUG="true", LOG_LEVEL="debug")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "debug": True,
        "log_level": "DEBUG",
        "has_app_env": False,
    }


def test_invalid_log_level_is_rejected() -> None:
    result = run_settings_import(LOG_LEVEL="verbose")

    assert result.returncode != 0
    assert "LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL" in result.stderr
