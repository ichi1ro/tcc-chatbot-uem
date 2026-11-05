from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
pytestmark = pytest.mark.security

CADDY_IMAGE = (
    "caddy:2.11.4-alpine@sha256:98eb57d882ccd5213d1688764db10c1ca2c58a1ca3a6717a3411ad798f7a423a"
)


def _yaml(path: str) -> dict[str, object]:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


def test_gateway_is_pinned_non_root_read_only_and_loopback_only() -> None:
    compose = _yaml("compose.gateway.yaml")
    services = compose["services"]
    caddy = services["caddy"]

    assert set(services) == {"caddy"}
    assert caddy["image"] == CADDY_IMAGE
    assert caddy["platform"] == "linux/amd64"
    assert caddy["user"] == "10001:10001"
    assert caddy["read_only"] is True
    assert caddy["cap_drop"] == ["ALL"]
    assert caddy["cap_add"] == ["NET_BIND_SERVICE"]
    assert caddy.get("privileged") is not True
    assert caddy["security_opt"] == ["no-new-privileges:true"]
    assert caddy["ports"] == [
        "${GATEWAY_BIND_ADDRESS:-127.0.0.1}:${GATEWAY_HTTP_PORT:-8080}:${GATEWAY_HTTP_PORT:-8080}"
    ]
    assert caddy["volumes"] == ["./docker/gateway/Caddyfile:/etc/caddy/Caddyfile:ro"]
    assert not any("/var/run/docker.sock" in mount for mount in caddy["volumes"])
    assert {entry.split(":", 1)[0] for entry in caddy["tmpfs"]} == {
        "/config",
        "/data",
        "/tmp",
    }
    assert "healthcheck" in caddy
    assert set(caddy["networks"]) == {"gateway", "edge"}
    assert compose["networks"]["gateway"]["external"] is True
    assert compose["networks"]["edge"].get("external") is not True


def test_gateway_routes_only_named_http_upstreams() -> None:
    caddyfile = (ROOT / "docker/gateway/Caddyfile").read_text(encoding="utf-8")

    for required in (
        "admin off",
        "auto_https off",
        "GATEWAY_HTTP_PORT:8080",
        "@gateway_health",
        "host gateway.test",
        "path /health/live",
        "@agent_bot_noop",
        "method POST",
        "path /webhooks/chatwoot/agent-bot-noop",
        "respond 204",
        "@rag host rag.test",
        "reverse_proxy django-api:8001",
        "@chatwoot host chatwoot.test",
        "reverse_proxy chatwoot-rails:3000",
        "request>headers delete",
        'request>uri regexp \\?.* ""',
        "resp_headers delete",
        'respond "gateway route not found" 404',
    ):
        assert required in caddyfile
    for forbidden in (
        "request_body",
        "rewrite",
        "header_up",
        "docker.sock",
    ):
        assert forbidden not in caddyfile


def test_gateway_overlays_attach_only_authorized_http_processes() -> None:
    rag_overlay = _yaml("compose.gateway.django.yaml")
    chatwoot_overlay = _yaml("compose.gateway.chatwoot.yaml")
    rag = _yaml("compose.yaml")
    chatwoot = _yaml("compose.chatwoot.yaml")

    assert set(rag_overlay["services"]) == {"django-api", "django-worker"}
    assert set(chatwoot_overlay["services"]) == {"chatwoot-rails", "chatwoot-sidekiq"}
    assert set(rag_overlay["services"]["django-api"]["networks"]) == {
        "django-public",
        "django-private",
        "django-egress",
        "gateway",
    }
    assert set(rag_overlay["services"]["django-worker"]["networks"]) == {
        "django-private",
        "django-egress",
        "gateway",
    }
    for service in chatwoot_overlay["services"].values():
        assert service["networks"] == ["gateway"]

    assert "gateway" not in rag["services"]["django-postgres"]["networks"]
    assert "gateway" not in rag["services"]["django-redis"]["networks"]
    assert "gateway" not in rag["services"]["django-migrate"]["networks"]
    assert "gateway" not in chatwoot["services"]["chatwoot-postgres"]["networks"]
    assert "gateway" not in chatwoot["services"]["chatwoot-redis"]["networks"]
    assert "gateway" not in chatwoot["services"]["chatwoot-prepare"]["networks"]


def test_local_stack_command_enforces_network_and_bidirectional_smoke() -> None:
    script = (ROOT / "scripts/local-stack").read_text(encoding="utf-8")
    app_env = (ROOT / ".env.django.example").read_text(encoding="utf-8")
    chatwoot_env = (ROOT / ".env.chatwoot.example").read_text(encoding="utf-8")
    gateway_env = (ROOT / ".env.gateway.example").read_text(encoding="utf-8")

    for required in (
        "docker network create",
        "--internal",
        "'{{.Internal}}'",
        "'{{.Driver}}'",
        "config --quiet",
        'app_compose exec --no-TTY "${app_worker_service}"',
        "chatwoot_compose exec --no-TTY chatwoot-sidekiq",
        "http://chatwoot.test:",
        "http://rag.test:",
        "sync_chatwoot_integration",
        "sync-chatwoot",
        "sync-chatwoot recusa usuários reais",
        "CHATWOOT_SAFE_FETCH_ALLOW_PRIVATE_NETWORK",
        "CHATWOOT_PRE_CHAT_FORM_ENABLED",
        "CHATWOOT_PRE_CHAT_EMAIL_REQUIRED",
        "CHATWOOT_PRE_CHAT_NAME_REQUIRED",
        "--force-recreate",
        "sync-rag-integration.rb",
        "down --remove-orphans",
    ):
        assert required in script
    assert "down --volumes" not in script
    assert "APP_ENV" not in script
    assert "docker network rm" not in script
    assert "docker.sock" not in script
    assert "CHATWOOT_BASE_URL=http://chatwoot.test:8080" in app_env
    assert "CHATWOOT_FRONTEND_URL=http://chatwoot.test:8080" in chatwoot_env
    assert "CHATWOOT_SAFE_FETCH_ALLOW_PRIVATE_NETWORK=false" in chatwoot_env
    assert "CHATWOOT_PRE_CHAT_FORM_ENABLED=true" in chatwoot_env
    assert "CHATWOOT_PRE_CHAT_EMAIL_REQUIRED=true" in chatwoot_env
    assert "CHATWOOT_PRE_CHAT_NAME_REQUIRED=true" in chatwoot_env
    assert "GATEWAY_NETWORK_NAME=rag-tcc-gateway" in gateway_env
    assert "GATEWAY_BIND_ADDRESS=127.0.0.1" in gateway_env


def test_chatwoot_sync_uses_stdin_and_never_reports_secret_values() -> None:
    script = (ROOT / "scripts/local-stack").read_text(encoding="utf-8")
    sync = (ROOT / "docker/chatwoot/sync-rag-integration.rb").read_text(encoding="utf-8")

    assert "json.dump(payload, sys.stdout" in script
    assert (
        '"${automation_inbox_teams}" |\n    chatwoot_compose exec --no-TTY chatwoot-rails'
    ) in script
    assert ("/opt/rag-tcc-chatwoot/with-secrets.sh \\\n      bundle exec rails runner") in script
    assert "puts JSON.generate(result)" in sync
    assert "webhook_secret_matches:" in sync
    assert "agent_bot_token_matches:" in sync
    assert "pre_chat_form_enabled:" in sync
    assert "'name' => 'emailAddress'" in sync
    assert "'name' => 'fullName'" in sync
    assert "enable_email_collect:" in sync
    assert "webhook_secret:" not in sync
    assert "agent_bot_access_token:" not in sync
    assert "puts payload" not in sync
    assert "p payload" not in sync
