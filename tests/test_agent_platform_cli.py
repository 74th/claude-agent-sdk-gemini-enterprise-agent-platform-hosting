import json
from pathlib import Path

import pytest

from cas_hosting_adapter.release_config import load_release_config
from scripts import deploy


def test_agent_platform_preflight_rejects_placeholder_before_terraform() -> None:
    config = load_release_config(Path("release.agent-platform.example.yaml"))
    with pytest.raises(ValueError, match="immutable sha256"):
        deploy.validate_deployment_prerequisites(config)


def test_apply_stops_on_preflight_mismatch_before_external_operations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(deploy, "terraform", lambda *_args, **_kwargs: calls.append("terraform"))
    monkeypatch.setattr(
        deploy, "build_and_push_image", lambda *_args, **_kwargs: calls.append("build")
    )

    with pytest.raises(ValueError, match="immutable sha256"):
        deploy.apply(Path("release.agent-platform.example.yaml"), build=True)

    assert calls == []


def test_plan_stops_on_preflight_mismatch_before_terraform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        deploy,
        "terraform",
        lambda *_args, **_kwargs: pytest.fail("Terraform must not run for a placeholder image"),
    )

    with pytest.raises(ValueError, match="immutable sha256"):
        deploy.plan(Path("release.agent-platform.example.yaml"))


def test_build_and_push_uses_dockerfile_and_does_not_echo_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(deploy.subprocess, "run", lambda command, check: calls.append(command))
    deploy.build_and_push_image("us-central1-docker.pkg.dev/p/r/agent:release")
    assert calls[0][:4] == [
        "docker",
        "build",
        "--file",
        str(deploy.ROOT / "Dockerfile.agent-platform"),
    ]
    assert calls[1] == ["docker", "push", "us-central1-docker.pkg.dev/p/r/agent:release"]


def test_smoke_query_allow_lists_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps({"status": "completed", "output": "secret"}).encode()

    monkeypatch.setattr(deploy.urllib.request, "urlopen", lambda request, timeout: Response())
    result = deploy.smoke_query("https://runtime.example/", "00000000-0000-4000-8000-000000000001")
    assert result == {"status": "completed"}
    assert "output" not in result
