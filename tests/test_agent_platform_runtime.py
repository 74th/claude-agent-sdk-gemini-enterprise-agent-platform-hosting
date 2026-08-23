import json
from uuid import UUID

import httpx
import pytest

from cas_hosting_adapter.agent_platform_contract import AgentPlatformRequest
from cas_hosting_adapter.agent_platform_runtime import (
    create_agent_platform_app,
)
from cas_hosting_adapter.errors import ExecutionTemporaryError

RUN_ID = UUID("00000000-0000-4000-8000-000000000001")


@pytest.fixture
async def client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_agent_platform_app()),
        base_url="http://test",
    ) as value:
        yield value


async def test_health_check(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_successful_contract_request(client: httpx.AsyncClient) -> None:
    calls: list[AgentPlatformRequest] = []

    async def executor(request: AgentPlatformRequest) -> str:
        calls.append(request)
        return "done"

    app = create_agent_platform_app(executor)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as value:
        response = await value.post(
            "/",
            json={"input": {"contract_version": "1", "run_id": str(RUN_ID)}},
        )
    assert response.status_code == 200
    assert response.json()["output"] == "done"
    assert calls[0].run_id == RUN_ID


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [b"not-json", b"{}", json.dumps({"contract_version": "2", "run_id": str(RUN_ID)}).encode()],
)
async def test_invalid_json_version_and_required_fields_do_not_execute(
    body: bytes,
) -> None:
    calls = 0

    async def executor(_request: AgentPlatformRequest) -> str:
        nonlocal calls
        calls += 1
        return "must not run"

    app = create_agent_platform_app(executor)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/reasoning_engine", content=body)
    assert response.status_code == 400
    assert calls == 0


@pytest.mark.asyncio
async def test_temporary_dependency_failure_is_retryable_and_secret_free() -> None:
    async def executor(_request: AgentPlatformRequest) -> str:
        raise ExecutionTemporaryError("prompt and secret must not be returned")

    app = create_agent_platform_app(executor)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/", json={"run_id": str(RUN_ID)})
    assert response.status_code == 503
    assert response.json() == {"error": "execution_temporary"}
    assert "secret" not in response.text
