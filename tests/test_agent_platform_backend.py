from uuid import uuid4

import pytest

from cas_hosting_adapter.agent_platform_backend import (
    AgentPlatformBackend,
    normalize_agent_platform_state,
)
from cas_hosting_adapter.errors import (
    ExecutionNotFoundError,
    ExecutionPermissionError,
)
from cas_hosting_adapter.models import ExecutionReference, ExecutionState


class FakeQueryClient:
    def __init__(self) -> None:
        self.started: list[dict[str, object]] = []
        self.states: dict[str, object] = {}
        self.findings: dict[str, object] = {}

    def start_query(self, **kwargs: object) -> object:
        self.started.append(kwargs)
        name = f"queries/{len(self.started)}"
        self.states[name] = {"state": "QUEUED", "name": name}
        return {"name": name}

    def get_query(self, *, name: str) -> object:
        return self.states[name]

    def cancel_query(self, *, name: str) -> object:
        self.states[name] = {"state": "CANCELLED", "name": name}
        return self.states[name]

    def find_query(self, *, agent_resource: str, idempotency_key: str) -> object | None:
        return self.findings.get(idempotency_key)


def test_start_is_deterministic_and_body_contains_only_run_coordinates() -> None:
    client = FakeQueryClient()
    backend = AgentPlatformBackend(
        client, agent_resource="projects/p/locations/us-central1/reasoningEngines/a"
    )
    run_id = uuid4()
    first = backend.start(run_id)
    second = backend.start(run_id)
    assert first == second
    assert len(client.started) == 1
    payload = client.started[0]["payload"]
    assert payload == {"contract_version": "1", "run_id": str(run_id)}
    assert "prompt" not in str(payload)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("QUEUED", ExecutionState.PENDING),
        ("RUNNING", ExecutionState.RUNNING),
        ("SUCCEEDED", ExecutionState.SUCCEEDED),
        ("FAILED", ExecutionState.FAILED),
        ("CANCELLED", ExecutionState.CANCELLED),
    ],
)
def test_normalizes_query_states(state: str, expected: ExecutionState) -> None:
    assert normalize_agent_platform_state({"state": state}) is expected


def test_cancel_and_terminal_recancel_are_idempotent() -> None:
    client = FakeQueryClient()
    backend = AgentPlatformBackend(
        client, agent_resource="projects/p/locations/us-central1/reasoningEngines/a"
    )
    reference = backend.start(uuid4())
    assert backend.cancel(reference) is ExecutionState.CANCELLED
    assert backend.cancel(reference) is ExecutionState.CANCELLED


def test_error_classes_are_preserved() -> None:
    class PermissionClient(FakeQueryClient):
        def get_query(self, *, name: str) -> object:
            raise RuntimeError("PERMISSION_DENIED")

    backend = AgentPlatformBackend(
        PermissionClient(), agent_resource="projects/p/locations/us-central1/reasoningEngines/a"
    )
    reference = ExecutionReference(backend="agent_platform", name="queries/1")
    with pytest.raises(ExecutionPermissionError):
        backend.get(reference)


def test_missing_query_is_not_success() -> None:
    class MissingClient(FakeQueryClient):
        def get_query(self, *, name: str) -> object:
            raise RuntimeError("NOT_FOUND")

    backend = AgentPlatformBackend(
        MissingClient(), agent_resource="projects/p/locations/us-central1/reasoningEngines/a"
    )
    with pytest.raises(ExecutionNotFoundError):
        backend.get(ExecutionReference(backend="agent_platform", name="queries/missing"))
