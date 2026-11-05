from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
pytestmark = pytest.mark.security


def test_django_image_is_pinned_non_root_and_minimal() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "python:3.14.5-slim-trixie@sha256:" in dockerfile
    assert "USER 10002:10002" in dockerfile
    assert "ENTRYPOINT [\"/usr/local/bin/django-entrypoint\"]" in dockerfile
    assert "CMD [\"api\"]" in dockerfile
    assert "pip install --requirement requirements.lock" in dockerfile
    assert "pip uninstall --yes pip setuptools wheel" in dockerfile
    assert "docker/container-entrypoint.sh" not in dockerfile


def test_django_compose_is_isolated_secret_driven_and_data_compatible() -> None:
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]

    assert compose["name"] == "rag-tcc-django"
    assert set(services) == {
        "django-api",
        "django-migrate",
        "django-postgres",
        "django-redis",
        "django-worker",
        "django-scheduler",
    }
    for name in ("django-api", "django-migrate", "django-worker", "django-scheduler"):
        service = services[name]
        assert service["read_only"] is True
        assert service["cap_drop"] == ["ALL"]
        assert service["security_opt"] == ["no-new-privileges:true"]
        assert service.get("privileged") is not True
        assert "APP_ENV" not in service["environment"]

    assert services["django-postgres"]["environment"]["POSTGRES_DB"] == "rag_tcc_django"
    assert services["django-postgres"]["environment"]["POSTGRES_USER"] == "rag_tcc_django"
    assert services["django-postgres"]["volumes"] == [
        "django-postgres-data:/var/lib/postgresql/data"
    ]
    assert services["django-api"]["secrets"] == [
        "django_postgres_password",
        "django_secret_key",
    ]
    assert set(compose["volumes"]) == {
        "django-media",
        "django-postgres-data",
        "django-redis-data",
        "django-static",
    }
    assert compose["networks"]["django-private"]["internal"] is True


def test_django_settings_and_tests_are_postgresql_only() -> None:
    settings = (ROOT / "src/rag_tcc_django/settings.py").read_text(encoding="utf-8")
    test_settings = (ROOT / "src/rag_tcc_django/test_settings.py").read_text(
        encoding="utf-8"
    )
    test_compose = yaml.safe_load((ROOT / "compose.test.yaml").read_text(encoding="utf-8"))
    test_script = (ROOT / "scripts/test").read_text(encoding="utf-8")

    assert "django.db.backends.postgresql" in settings
    assert "django.db.backends.sqlite3" not in f"{settings}\n{test_settings}"
    assert "sqlite:///" not in f"{settings}\n{test_settings}"
    assert "APP_ENV" not in f"{settings}\n{test_settings}"
    assert set(test_compose["services"]) == {"django-test-postgres"}
    assert "pgvector/pgvector:" in test_compose["services"]["django-test-postgres"][
        "image"
    ]
    assert "TEST_DJANGO_DATABASE_URL" in test_script
    assert ".venv/bin/pytest" in test_script
