"""Single-input Agent Platform and legacy release deployment CLI."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from cas_hosting_adapter.agent_platform_deployment import (
    AgentPlatformDeploymentAdapter,
    GoogleAgentHostingClient,
)
from cas_hosting_adapter.release_config import ReleaseConfig, load_release_config

ROOT = Path(__file__).resolve().parents[1]


def validate_deployment_prerequisites(config: ReleaseConfig) -> None:
    """Reject placeholders and secret-like settings before any external write."""
    if config.execution_platform == "agent-platform":
        if "replace-with" in config.image or "@sha256:" not in config.image:
            raise ValueError("Agent Platform image must be an immutable sha256 reference")


def build_and_push_image(
    image: str, *, dockerfile: Path = ROOT / "Dockerfile.agent-platform"
) -> None:
    """Build and push the configured immutable image without embedding credentials."""
    if "@sha256:" in image:
        tag = image.split("@sha256:", 1)[0]
    else:
        tag = image
    subprocess.run(
        ["docker", "build", "--file", str(dockerfile), "--tag", tag, str(ROOT)], check=True
    )
    subprocess.run(["docker", "push", tag], check=True)


def smoke_query(url: str, run_id: str) -> dict[str, object]:
    """Call only the public contract and return an allow-listed response."""
    body = json.dumps({"contract_version": "1", "run_id": run_id}).encode()
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            parsed = json.loads(response.read())
    except (urllib.error.URLError, json.JSONDecodeError) as error:
        raise RuntimeError("Agent Platform smoke query failed") from error
    if not isinstance(parsed, dict):
        raise RuntimeError("Agent Platform smoke query returned an invalid response")
    return {
        key: parsed[key]
        for key in ("contract_version", "run_id", "status", "error_code")
        if key in parsed
    }


def terraform(config: ReleaseConfig, action: str, *, dry_run: bool = False) -> None:
    """Run Terraform from the same validated YAML values used by Python."""
    variables = config.terraform_variables()
    with tempfile.NamedTemporaryFile(mode="w", suffix=".tfvars.json", encoding="utf-8") as file:
        json.dump(variables, file, sort_keys=True)
        file.flush()
        base = ["terraform", f"-chdir={ROOT / 'terraform'}"]
        subprocess.run([*base, "init", "-backend=false"], check=True)
        command = "plan" if dry_run else action
        args = [*base, command, f"-var-file={file.name}"]
        if action in {"apply", "destroy"} and not dry_run:
            args.insert(3, "-auto-approve")
        subprocess.run(args, check=True)


def validate(config_path: Path) -> ReleaseConfig:
    config = load_release_config(config_path)
    print(
        json.dumps(
            {"valid": True, "execution_platform": config.execution_platform}, ensure_ascii=False
        )
    )
    return config


def _agent_adapter(config: ReleaseConfig) -> AgentPlatformDeploymentAdapter:
    if config.agent_platform is None:
        raise ValueError("agent_platform settings are required")
    return AgentPlatformDeploymentAdapter(
        GoogleAgentHostingClient(project=config.project_id, region=config.region),
        project=config.project_id,
        region=config.region,
    )


def plan(config_path: Path) -> int:
    config = validate(config_path)
    validate_deployment_prerequisites(config)
    print(
        json.dumps(
            {"terraform": "plan", "api": "read-only", "external_changes": False}, ensure_ascii=False
        )
    )
    terraform(config, "plan", dry_run=True)
    if config.execution_platform == "agent-platform" and config.agent_platform is not None:
        print(
            json.dumps(
                {
                    "agent": config.agent_platform.name,
                    "identity_type": config.agent_platform.identity_type,
                    "gateway_enabled": bool(
                        config.agent_platform.gateway and config.agent_platform.gateway.enabled
                    ),
                    "api_change": "update-or-create",
                },
                ensure_ascii=False,
            )
        )
    return 0


def apply(config_path: Path, *, build: bool = False, smoke_url: str | None = None) -> int:
    config = validate(config_path)
    validate_deployment_prerequisites(config)
    if build:
        build_and_push_image(config.image)
    terraform(config, "apply")
    if config.execution_platform == "agent-platform":
        runtime_environment = {
            "CLOUD_RUN_REGION": config.region,
            "FIRESTORE_DATABASE": config.firestore_database,
            "WORKSPACE_BUCKET": config.bucket_name,
            "EXECUTION_PLATFORM": "agent-platform",
            "AGENT_PLATFORM_AGENT_RESOURCE": config.agent_platform.resource or "",
            "TASK_TIMEOUT_SECONDS": str(config.task_timeout_seconds),
            "QUESTION_TIMEOUT_SECONDS": str(config.question_timeout_seconds),
            "CLOUD_ML_REGION": config.vertex_region,
            "ANTHROPIC_VERTEX_PROJECT_ID": config.project_id,
            "CLAUDE_CODE_USE_VERTEX": "1",
            "CLAUDE_MODEL": config.claude_model,
            "LOG_LEVEL": config.log_level,
            # Agent Identity's certificate-bound token cannot be shared by
            # Google client libraries unless this explicit runtime opt-out is
            # enabled. Keep this in the development BYOC contract rather than
            # silently weakening authentication in other deployments.
            "GOOGLE_API_PREVENT_AGENT_TOKEN_SHARING_FOR_GCP_SERVICES": "false",
        }
        result = _agent_adapter(config).apply(
            image=config.image,
            settings=config.agent_platform,
            runtime_environment=runtime_environment,
        )  # type: ignore[arg-type]
        assert result is not None
        print(json.dumps(result.__dict__, ensure_ascii=False, sort_keys=True))
    if smoke_url:
        print(
            json.dumps(
                smoke_query(smoke_url, "deploy-smoke"),
                ensure_ascii=False,
                sort_keys=True,
            )
        )
    return 0


def verify(config_path: Path) -> int:
    config = validate(config_path)
    if config.execution_platform == "agent-platform":
        result = _agent_adapter(config).verify(settings=config.agent_platform)  # type: ignore[arg-type]
        print(json.dumps(result.__dict__, ensure_ascii=False, sort_keys=True))
    else:
        terraform(config, "plan", dry_run=True)
    return 0


def delete(config_path: Path) -> int:
    config = validate(config_path)
    if config.execution_platform == "agent-platform":
        _agent_adapter(config).delete(settings=config.agent_platform)  # type: ignore[arg-type]
    terraform(config, "destroy")
    return 0


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if (
        raw
        and not raw[0].startswith("-")
        and raw[0] not in {"validate", "plan", "apply", "verify", "delete"}
    ):
        path = raw.pop(0)
        raw = ["apply" if "--apply" in raw else "plan", path]
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "plan", "apply", "verify", "delete"):
        child = sub.add_parser(command)
        child.add_argument("config", type=Path)
        if command == "apply":
            child.add_argument("--build", action="store_true")
            child.add_argument("--smoke-url")
    args = parser.parse_args(raw)
    handlers = {
        "validate": lambda: validate(args.config) and 0,
        "plan": lambda: plan(args.config),
        "apply": lambda: apply(args.config, build=args.build, smoke_url=args.smoke_url),
        "verify": lambda: verify(args.config),
        "delete": lambda: delete(args.config),
    }
    try:
        return handlers[args.command]()
    except (RuntimeError, ValueError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
