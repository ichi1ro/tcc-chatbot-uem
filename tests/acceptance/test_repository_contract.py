from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.acceptance

ROOT = Path(__file__).parents[2]


def _yaml(path: str) -> dict[str, object]:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


def test_application_layout_is_complete() -> None:
    required_paths = (
        "Dockerfile",
        "compose.yaml",
        "compose.test.yaml",
        "compose.gateway.django.yaml",
        "scripts/test",
        "src/rag_tcc_django/__init__.py",
        "src/rag_tcc_django/documents/admin.py",
        "src/rag_tcc_django/rag/langchain.py",
    )
    assert all((ROOT / path).exists() for path in required_paths)

    application_packages = {
        path.name
        for path in (ROOT / "src").iterdir()
        if path.is_dir() and (path / "__init__.py").is_file()
    }
    assert application_packages == {"rag_tcc_django"}


def test_packaging_declares_the_complete_runtime_contract() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = {
        dependency.split("[", 1)[0].split("=", 1)[0].lower()
        for dependency in pyproject["project"]["dependencies"]
    }
    assert dependencies == {
        "celery",
        "django",
        "django-ninja",
        "httpx",
        "langchain-core",
        "langchain-openai",
        "langchain-text-splitters",
        "pgvector",
        "psycopg",
        "pydantic",
        "pymupdf",
        "redis",
        "uvicorn",
        "whitenoise",
    }

    scripts = pyproject["project"]["scripts"]
    assert set(scripts) == {
        "rag-tcc-django",
        "rag-tcc-django-manage",
        "rag-tcc-django-worker",
    }
    assert all(target.startswith("rag_tcc_django.") for target in scripts.values())
    assert pyproject["tool"]["coverage"]["run"]["source"] == ["rag_tcc_django"]


def test_root_artifacts_describe_the_django_runtime() -> None:
    compose = _yaml("compose.yaml")
    assert compose["name"] == "rag-tcc-django"
    assert set(compose["services"]) == {
        "django-api",
        "django-migrate",
        "django-postgres",
        "django-redis",
        "django-worker",
        "django-scheduler",
    }
    assert set(compose["volumes"]) == {
        "django-media",
        "django-postgres-data",
        "django-redis-data",
        "django-static",
    }

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    launcher = (ROOT / "scripts/local-stack").read_text(encoding="utf-8")
    gateway = (ROOT / "docker/gateway/Caddyfile").read_text(encoding="utf-8")
    assert "docker/django-entrypoint.sh" in dockerfile
    assert "requirements.lock" in dockerfile
    assert "--file compose.yaml" in launcher
    assert "--file compose.gateway.django.yaml" in launcher
    assert "reverse_proxy django-api:8001" in gateway
    assert "reverse_proxy chatwoot-rails:3000" in gateway


def test_primary_guides_describe_the_django_application() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    combined = readme.lower()
    assert "django admin" in combined
    assert "django ninja" in combined
    assert "langchain" in combined
