from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
pytestmark = pytest.mark.security


def test_chatwoot_compose_is_pinned_isolated_and_secret_driven() -> None:
    chatwoot = (ROOT / "compose.chatwoot.yaml").read_text(encoding="utf-8")
    application = (ROOT / "compose.yaml").read_text(encoding="utf-8")

    assert (
        "chatwoot/chatwoot:v4.16.0-ce@sha256:"
        "b7586df5482800128993be6cfbf6b2e462ab798c6145216ba0690604ae0e2af1"
    ) in chatwoot
    assert ":latest" not in chatwoot
    assert "platform: linux/amd64" in chatwoot
    assert chatwoot.count("\n    ports:") == 1
    assert "chatwoot-private:\n    internal: true" in chatwoot
    assert "chatwoot-postgres-data" in chatwoot
    assert "chatwoot-redis-data" in chatwoot
    assert "chatwoot-storage" in chatwoot
    assert "/run/secrets/chatwoot_postgres_password" in chatwoot
    assert "/run/secrets/chatwoot_redis_password" in chatwoot
    assert "/run/secrets/chatwoot_secret_key_base" in chatwoot
    assert (
        "SAFE_FETCH_ALLOW_PRIVATE_NETWORK: ${CHATWOOT_SAFE_FETCH_ALLOW_PRIVATE_NETWORK:-false}"
    ) in chatwoot
    assert "DEFAULT_LOCALE: ${CHATWOOT_DEFAULT_LOCALE:-pt_BR}" in chatwoot
    assert (
        "./docker/chatwoot/sync-rag-integration.rb:/opt/rag-tcc-chatwoot/sync-rag-integration.rb:ro"
    ) in chatwoot
    assert (
        "./docker/chatwoot/team.json.jbuilder:/app/app/views/api/v1/models/_team.json.jbuilder:ro"
    ) in chatwoot
    assert "DAC_READ_SEARCH" in chatwoot
    assert "POSTGRES_PASSWORD:" not in chatwoot
    assert "SECRET_KEY_BASE:" not in chatwoot
    assert "chatwoot" not in application.lower()


def test_chatwoot_team_serializer_supports_agent_bot_conversations() -> None:
    serializer = (ROOT / "docker/chatwoot/team.json.jbuilder").read_text(encoding="utf-8")

    assert "Current.user.respond_to?(:teams)" in serializer
    assert "Current.user.teams.include?(resource)" in serializer
    assert "api_access_token" not in serializer


def test_chatwoot_runtime_secret_scripts_do_not_trace_or_embed_values() -> None:
    wrapper = (ROOT / "docker/chatwoot/with-secrets.sh").read_text(encoding="utf-8")
    redis = (ROOT / "docker/chatwoot/redis-entrypoint.sh").read_text(encoding="utf-8")

    assert "set -x" not in wrapper
    assert "set -x" not in redis
    assert 'exec "$@"' in wrapper
    assert "requirepass %s" in redis
    assert "--reuid redis --regid redis --clear-groups" in redis
