import json
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from cas_hosting_adapter.agent_platform_contract import (
    MAX_CONTEXT_BYTES,
    AgentPlatformRequest,
    query_payload,
)

FIXTURES = Path("tests/fixtures/agent_platform")


def test_contract_fixture_is_loadable_and_payload_is_minimal() -> None:
    request = AgentPlatformRequest.model_validate_json(
        (FIXTURES / "rest_query_request.json").read_text()
    )
    assert request.run_id == UUID("00000000-0000-4000-8000-000000000001")
    assert query_payload(request) == {
        "contract_version": "1",
        "run_id": "00000000-0000-4000-8000-000000000001",
        "context": {"trace_id": "trace-fixture-1", "caller": "fixture-test"},
    }


def test_run_id_only_request_is_valid() -> None:
    request = AgentPlatformRequest(run_id=UUID("00000000-0000-4000-8000-000000000001"))
    assert query_payload(request) == {"contract_version": "1", "run_id": str(request.run_id)}


@pytest.mark.parametrize(
    "value",
    [
        {"run_id": "00000000-0000-4000-8000-000000000001", "unexpected": True},
        {"contract_version": "2", "run_id": "00000000-0000-4000-8000-000000000001"},
        {"contract_version": "1", "run_id": "not-a-uuid"},
        {
            "contract_version": "1",
            "run_id": "00000000-0000-4000-8000-000000000001",
            "context": {"trace_id": 1},
        },
        {
            "contract_version": "1",
            "run_id": "00000000-0000-4000-8000-000000000001",
            "context": {"api_key": "secret"},
        },
    ],
)
def test_contract_rejects_unknown_types_versions_and_secret_intent(
    value: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        AgentPlatformRequest.model_validate(value)


def test_contract_rejects_context_size() -> None:
    value = {
        "contract_version": "1",
        "run_id": "00000000-0000-4000-8000-000000000001",
        "context": {"trace_id": "x" * MAX_CONTEXT_BYTES},
    }
    with pytest.raises(ValidationError):
        AgentPlatformRequest.model_validate(value)


def test_fixture_query_job_has_no_secret_or_prompt() -> None:
    raw = json.loads((FIXTURES / "long_running_query.json").read_text())
    encoded = json.dumps(raw)
    assert "prompt" not in encoded
    assert "secret" not in encoded.lower()
