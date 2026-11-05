"""Configurações determinísticas usadas somente pelo pytest."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
os.environ["DJANGO_DATABASE_URL"] = os.getenv(
    "TEST_DJANGO_DATABASE_URL",
    "postgresql://rag_tcc_django@127.0.0.1:55432/rag_tcc_django",
)
test_password_file = os.getenv(
    "TEST_DJANGO_DATABASE_PASSWORD_FILE",
    str(PROJECT_ROOT / ".secrets" / "django_postgres_password.txt"),
)
if Path(test_password_file).is_file():
    os.environ["DJANGO_DATABASE_PASSWORD_FILE"] = test_password_file
else:
    os.environ.pop("DJANGO_DATABASE_PASSWORD_FILE", None)
os.environ.pop("DJANGO_SECRET_KEY_FILE", None)
os.environ["DJANGO_SECRET_KEY"] = "test-only-secret-" + ("x" * 64)

from rag_tcc_django.settings import *  # noqa: E402,F403

DATABASES["default"]["CONN_MAX_AGE"] = 0  # noqa: F405
DATABASES["default"]["CONN_HEALTH_CHECKS"] = False  # noqa: F405
ALLOWED_HOSTS = [*ALLOWED_HOSTS, "testserver"]  # noqa: F405
MEDIA_ROOT = Path("/tmp/rag_tcc_django_pytest_media")
STATIC_ROOT = Path("/tmp/rag_tcc_django_pytest_static")
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
