from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.acceptance

ROOT = Path(__file__).parents[2]
SCRIPT = ROOT / "tests/acceptance/gateway_runtime_acceptance.sh"


def test_gateway_acceptance_script_covers_runtime_contract() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    for required in (
        "docker network create",
        "--internal",
        "gateway_compose up --detach --wait",
        "10001:10001",
        "ReadonlyRootfs",
        "django-api:8001",
        "rag.test:",
        "chatwoot.test:",
        "unknown.test:",
        "internal_routes",
    ):
        assert required in source
    assert "docker.sock" not in source
    assert "down --volumes" not in source


@pytest.mark.integration
def test_gateway_runtime_acceptance() -> None:
    if os.getenv("RUN_GATEWAY_ACCEPTANCE") != "1":
        pytest.skip("set RUN_GATEWAY_ACCEPTANCE=1 to run Docker gateway acceptance")
    report = Path(
        os.getenv(
            "GATEWAY_ACCEPTANCE_REPORT_PATH",
            "/tmp/rag-tcc-gateway-acceptance-report.json",
        )
    )
    subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=ROOT,
        env=os.environ.copy(),
        check=True,
        timeout=300,
    )
    result = json.loads(report.read_text(encoding="utf-8"))

    assert result["status"] == "passed"
    assert result["network_internal"] is True
    assert result["host_routes"] == 2
    assert result["internal_routes"] == 2
    assert result["unknown_host_status"] == 404
