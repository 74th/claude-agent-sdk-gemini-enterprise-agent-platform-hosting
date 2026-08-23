import pytest

from cas_hosting_adapter.agent_platform_deployment import (
    AgentPlatformDeploymentAdapter,
    build_agent_config,
)
from cas_hosting_adapter.errors import ConfigurationError
from cas_hosting_adapter.release_config import AgentPlatformReleaseSettings


class FakeAgentClient:
    def __init__(self, current=None):
        self.current = current
        self.calls = []

    def get_agent(self, *, name):
        self.calls.append(("get", name))
        return self.current

    def create_agent(self, *, name, config):
        self.calls.append(("create", name, config))
        self.current = {"identity_type": "AGENT_IDENTITY", "agent_identity": "principal://agent/1"}
        return self.current

    def update_agent(self, *, name, config):
        self.calls.append(("update", name, config))
        return self.current

    def patch_gateway(self, **kwargs):
        self.calls.append(("gateway", kwargs))

    def delete_agent(self, *, name):
        self.calls.append(("delete", name))


def settings(**kwargs):
    return AgentPlatformReleaseSettings(
        name="agent", service_account="runtime@example.com", **kwargs
    )


def test_config_uses_agent_identity_and_no_credentials() -> None:
    config = build_agent_config(image="example/image@sha256:abc", settings=settings())
    assert config["identity_type"] == "AGENT_IDENTITY"
    assert "service_account" not in config
    assert "api_key" not in str(config).lower()


def test_apply_is_create_or_update_and_reads_identity() -> None:
    client = FakeAgentClient()
    adapter = AgentPlatformDeploymentAdapter(client, project="p", region="us-central1")
    result = adapter.apply(image="image", settings=settings())
    assert result is not None
    assert result.agent_created is True
    assert result.agent_identity == "principal://agent/1"
    assert [call[0] for call in client.calls] == ["get", "create"]


def test_existing_non_agent_identity_is_rejected_without_recreation() -> None:
    client = FakeAgentClient({"identity_type": "SERVICE_ACCOUNT"})
    adapter = AgentPlatformDeploymentAdapter(client, project="p", region="us-central1")
    with pytest.raises(ConfigurationError):
        adapter.apply(image="image", settings=settings())
    assert [call[0] for call in client.calls] == ["get"]


def test_gateway_is_patched_with_identity_and_policy() -> None:
    client = FakeAgentClient()
    adapter = AgentPlatformDeploymentAdapter(client, project="p", region="us-central1")
    adapter.apply(
        image="image",
        settings=settings(
            gateway={"enabled": True, "resource": "gateways/g", "policy": "policies/p"}
        ),
    )
    gateway = next(call for call in client.calls if call[0] == "gateway")
    assert gateway[1]["agent_identity"] == "principal://agent/1"


def test_dry_run_does_not_create_or_patch() -> None:
    client = FakeAgentClient()
    adapter = AgentPlatformDeploymentAdapter(client, project="p", region="us-central1")
    assert adapter.apply(image="image", settings=settings(), dry_run=True) is None
    assert [call[0] for call in client.calls] == ["get"]
