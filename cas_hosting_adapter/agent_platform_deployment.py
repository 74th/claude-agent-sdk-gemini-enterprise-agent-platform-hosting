"""Idempotent Agent Hosting and Agent Gateway API operations."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic, sleep
from typing import Any, Protocol, cast

from .errors import ConfigurationError, ExecutionPermissionError, ExecutionTemporaryError
from .release_config import AgentPlatformReleaseSettings


class AgentHostingClient(Protocol):
    def get_agent(self, *, name: str) -> object | None: ...
    def create_agent(self, *, name: str, config: dict[str, Any]) -> object: ...
    def update_agent(self, *, name: str, config: dict[str, Any]) -> object: ...
    def patch_gateway(
        self, *, name: str, gateway: str, policy: str, agent_identity: str
    ) -> object: ...
    def delete_agent(self, *, name: str) -> object: ...


class GoogleAgentHostingClient:
    """Small REST adapter for API operations not covered by Terraform."""

    def __init__(self, *, project: str, region: str) -> None:
        self._project = project
        self._region = region

    def _session(self) -> Any:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        return AuthorizedSession(credentials)  # type: ignore[no-untyped-call]

    def _base(self) -> str:
        return f"https://{self._region}-aiplatform.googleapis.com/v1"

    @staticmethod
    def _http_error(response: Any, operation: str) -> RuntimeError:
        message = ""
        try:
            error = response.json().get("error", {})
            message = str(error.get("message", ""))[:300]
        except (AttributeError, TypeError, ValueError):
            pass
        suffix = f": {message}" if message else ""
        return RuntimeError(
            f"Agent Platform Agent {operation} failed (HTTP {response.status_code}){suffix}"
        )

    def get_agent(self, *, name: str) -> object | None:
        session = self._session()
        # Agent Runtime names contain a provider-issued numeric ID. The YAML
        # name is the display name, so resolve it through the collection before
        # attempting a resource GET.
        if not name.rsplit("/", 1)[-1].isdigit():
            parent = name.split("/reasoningEngines/", 1)[0]
            response = session.get(f"{self._base()}/{parent}/reasoningEngines", timeout=120)
            if not response.ok:
                raise self._http_error(response, "lookup")
            for agent in response.json().get("reasoningEngines", []):
                if isinstance(agent, dict) and agent.get("displayName") == name.rsplit("/", 1)[-1]:
                    return cast(object, agent)
            return None
        response = session.get(f"{self._base()}/{name}", timeout=120)
        if response.status_code == 404:
            return None
        if not response.ok:
            raise self._http_error(response, "lookup")
        return cast(object, response.json())

    def create_agent(self, *, name: str, config: dict[str, Any]) -> object:
        parent = name.split("/reasoningEngines/", 1)[0]
        response = self._session().post(
            f"{self._base()}/{parent}/reasoningEngines",
            json=_rest_agent_config(config),
            timeout=120,
        )
        if not response.ok:
            raise self._http_error(response, "creation")
        return self._wait_operation(response.json())

    def update_agent(self, *, name: str, config: dict[str, Any]) -> object:
        response = self._session().patch(
            f"{self._base()}/{name}?updateMask=spec",
            json=_rest_agent_config(config),
            timeout=120,
        )
        if not response.ok:
            raise self._http_error(response, "update")
        return self._wait_operation(response.json())

    def _wait_operation(self, operation: dict[str, Any]) -> object:
        operation_name = operation.get("name")
        if not isinstance(operation_name, str) or "/operations/" not in operation_name:
            return cast(object, operation)
        deadline = monotonic() + 900
        while True:
            response = self._session().get(f"{self._base()}/{operation_name}", timeout=120)
            if not response.ok:
                raise self._http_error(response, "operation lookup")
            current = response.json()
            if current.get("done"):
                error = current.get("error")
                if isinstance(error, dict):
                    message = str(error.get("message", ""))[:300]
                    raise RuntimeError(f"Agent Platform Agent operation failed: {message}")
                return cast(object, current.get("response", current))
            if monotonic() >= deadline:
                raise ExecutionTemporaryError("Agent Platform Agent operation timed out")
            sleep(5)

    def patch_gateway(self, *, name: str, gateway: str, policy: str, agent_identity: str) -> object:
        if not gateway.startswith("projects/") and not gateway.startswith("gateways/"):
            raise ConfigurationError("Agent Gateway resource must be a resource name")
        if not policy.strip() or not agent_identity.startswith("principal://"):
            raise ConfigurationError("Gateway policy and Agent Identity are required")
        body = {
            "spec": {
                "deploymentSpec": {
                    "agentGatewayConfig": {
                        "agentToAnywhereConfig": {"agentGateway": gateway},
                        "policy": policy,
                        "agentIdentity": agent_identity,
                    }
                }
            }
        }
        response = self._session().patch(
            f"{self._base()}/{name}?updateMask=spec.deploymentSpec.agentGatewayConfig",
            json=body,
            timeout=120,
        )
        if not response.ok:
            raise ExecutionPermissionError("Agent Gateway association was rejected")
        return response.json()

    def delete_agent(self, *, name: str) -> object:
        response = self._session().delete(f"{self._base()}/{name}", timeout=120)
        if response.status_code not in {200, 202, 204, 404}:
            raise RuntimeError("Agent Platform Agent deletion failed")
        return response.json() if response.content else None


@dataclass(frozen=True)
class AgentDeploymentResult:
    resource_name: str
    identity_type: str
    agent_identity: str
    agent_created: bool
    gateway_configured: bool


def agent_resource_name(project: str, region: str, name: str) -> str:
    if not project or not region or not name:
        raise ConfigurationError("project, region, and agent name are required")
    return f"projects/{project}/locations/{region}/reasoningEngines/{name}"


def _rest_agent_config(config: dict[str, Any]) -> dict[str, Any]:
    """Convert SDK-style config keys to the Vertex REST JSON names."""
    return {
        "displayName": config["display_name"],
        "spec": {
            "agentFramework": config["agent_framework"],
            "containerSpec": {"imageUri": config["container_spec"]["image_uri"]},
            "identityType": config["identity_type"],
            "deploymentSpec": {
                "env": [
                    {"name": key, "value": value}
                    for key, value in config.get("env_vars", {}).items()
                ]
            },
            "classMethods": [
                {
                    "name": method["name"],
                    "api_mode": method.get("api_mode", ""),
                    "parameters": method["parameters"],
                }
                for method in config.get("class_methods", [])
            ],
        },
    }


def build_agent_config(
    *,
    image: str,
    settings: AgentPlatformReleaseSettings,
    runtime_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    if not image.strip():
        raise ConfigurationError("Agent Platform image must not be blank")
    # The Agent Identity API rejects service_account alongside
    # AGENT_IDENTITY. The service account is still validated in YAML and is
    # provisioned by Terraform; this payload intentionally uses the Identity.
    return {
        "display_name": settings.name,
        "agent_framework": "custom",
        "container_spec": {"image_uri": image},
        "identity_type": "AGENT_IDENTITY",
        "env_vars": dict(runtime_environment or {}),
        "class_methods": [
            {
                "name": "query",
                "api_mode": "",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "contract_version": {"type": "string"},
                        "run_id": {"type": "string"},
                    },
                    "required": ["contract_version", "run_id"],
                },
            }
        ],
    }


def _field(value: object, name: str, default: object = None) -> object:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _agent_identity(value: object) -> str | None:
    for candidate in ("agent_identity", "identity", "principal", "effectiveIdentity"):
        result = _field(value, candidate)
        if isinstance(result, str) and result:
            return result
    spec = _field(value, "spec")
    for candidate in ("agent_identity", "identity", "principal", "effectiveIdentity"):
        identity = _field(spec, candidate)
        if isinstance(identity, str) and identity:
            return identity
    return None


def _identity_type(value: object) -> str | None:
    identity_type = _field(value, "identity_type") or _field(value, "identityType")
    if isinstance(identity_type, str) and identity_type:
        return identity_type
    spec = _field(value, "spec")
    identity_type = _field(spec, "identity_type") or _field(spec, "identityType")
    return identity_type if isinstance(identity_type, str) and identity_type else None


class AgentPlatformDeploymentAdapter:
    def __init__(self, client: AgentHostingClient, *, project: str, region: str) -> None:
        self._client = client
        self._project = project
        self._region = region

    def apply(
        self,
        *,
        image: str,
        settings: AgentPlatformReleaseSettings,
        runtime_environment: dict[str, str] | None = None,
        dry_run: bool = False,
    ) -> AgentDeploymentResult | None:
        if settings.identity_type != "AGENT_IDENTITY":
            raise ConfigurationError("Agent Platform identity_type must be AGENT_IDENTITY")
        name = agent_resource_name(self._project, self._region, settings.name)
        config = build_agent_config(
            image=image, settings=settings, runtime_environment=runtime_environment
        )
        current = self._client.get_agent(name=name)
        created = current is None
        if current is not None and _identity_type(current) not in (None, "AGENT_IDENTITY"):
            raise ConfigurationError("existing Agent does not use AGENT_IDENTITY")
        if dry_run:
            return None
        resource_name = str(_field(current, "name") or name) if current is not None else name
        if current is None:
            current = self._client.create_agent(name=name, config=config)
        else:
            current = self._client.update_agent(name=resource_name, config=config)
        refreshed = current
        identity = _agent_identity(current)
        if not identity:
            refreshed = self._client.get_agent(name=name)
            identity = _agent_identity(refreshed)
        if not identity:
            raise ExecutionTemporaryError("Agent Identity was not returned after deployment")
        resource_name = str(_field(refreshed, "name") or resource_name)
        if settings.gateway is not None and settings.gateway.enabled:
            if not settings.gateway.resource or not settings.gateway.policy:
                raise ConfigurationError("enabled Gateway requires resource and policy")
            self._client.patch_gateway(
                name=resource_name,
                gateway=settings.gateway.resource,
                policy=settings.gateway.policy,
                agent_identity=identity,
            )
            gateway_configured = True
        else:
            gateway_configured = False
        return AgentDeploymentResult(
            resource_name, "AGENT_IDENTITY", identity, created, gateway_configured
        )

    def verify(self, *, settings: AgentPlatformReleaseSettings) -> AgentDeploymentResult:
        name = agent_resource_name(self._project, self._region, settings.name)
        current = self._client.get_agent(name=name)
        if current is None:
            raise ConfigurationError("Agent Platform Agent was not found")
        identity_type = _identity_type(current)
        if identity_type != "AGENT_IDENTITY":
            raise ConfigurationError("deployed Agent does not use AGENT_IDENTITY")
        identity = _agent_identity(current)
        if not identity:
            raise ConfigurationError("deployed Agent has no Agent Identity")
        return AgentDeploymentResult(
            str(_field(current, "name") or name),
            identity_type,
            identity,
            False,
            bool(settings.gateway and settings.gateway.enabled),
        )

    def delete(self, *, settings: AgentPlatformReleaseSettings, dry_run: bool = False) -> None:
        if not dry_run:
            self._client.delete_agent(
                name=agent_resource_name(self._project, self._region, settings.name)
            )
