"""ASGI boundary and durable run adapter for Agent Platform BYOC."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .agent_adapter import ClaudeAgentAdapter
from .agent_platform_contract import (
    CONTRACT_VERSION,
    AgentPlatformRequest,
    AgentPlatformResponse,
    redact_context,
)
from .errors import AgentError, HostingError
from .job_runner import JobInvocation
from .models import RunState
from .protocols import ChatStore, WorkspaceStore
from .runtime import ClaudeAgentConfig, RuntimePolicy, UsageHook, WorkspaceSetup

LOGGER = logging.getLogger(__name__)


class AgentPlatformExecutor(Protocol):
    async def __call__(self, request: AgentPlatformRequest) -> str | None: ...


class AgentPlatformRunService:
    """Reuse the existing claim, event, workspace and terminal-run contracts."""

    def __init__(
        self,
        chat_store: ChatStore,
        workspace_store: WorkspaceStore,
        *,
        agent_config: ClaudeAgentConfig | None = None,
        runtime_policy: RuntimePolicy | None = None,
        workspace_setup: WorkspaceSetup | None = None,
        usage_hook: UsageHook | None = None,
        adapter_factory: Callable[..., ClaudeAgentAdapter] = ClaudeAgentAdapter,
    ) -> None:
        self.chat_store = chat_store
        self.workspace_store = workspace_store
        self.agent_config = agent_config or ClaudeAgentConfig()
        self.runtime_policy = runtime_policy or RuntimePolicy()
        self.workspace_setup = workspace_setup
        self.usage_hook = usage_hook
        self.adapter_factory = adapter_factory

    async def __call__(self, request: AgentPlatformRequest) -> str | None:
        """Run a durable run; request fields cannot replace persisted input."""
        run = self.chat_store.get_run_for_job(request.run_id)
        if run.state.terminal:
            return run.result
        session = self.chat_store.get_session(run.user_id, run.session_id)
        # Resolve the immutable workspace before handing control to the SDK.
        # The adapter performs the same read while restoring the snapshot; this
        # early read makes the REST boundary fail before an agent starts when a
        # durable workspace is missing or corrupt.
        if session.snapshot is not None:
            self.workspace_store.get(session.snapshot)
        adapter = self.adapter_factory(
            agent_config=self.agent_config,
            chat_store=self.chat_store,
            workspace_store=self.workspace_store,
            runtime_policy=self.runtime_policy,
            workspace_setup=self.workspace_setup,
            usage_hook=self.usage_hook,
        )
        await adapter.run_job(JobInvocation(request.run_id, f"agent-platform:{request.run_id}"))
        current = self.chat_store.get_run_for_job(request.run_id)
        if current.state is RunState.FAILED:
            raise AgentError("Agent Platform run failed")
        if current.state is RunState.CANCELLED:
            return None
        return current.result


def _safe_request(raw: bytes) -> AgentPlatformRequest:
    """Decode both direct and Agent Platform's nested input envelope."""
    try:
        value: Any = json.loads(raw)
        if isinstance(value, str):
            value = json.loads(value)
        if isinstance(value, dict) and isinstance(value.get("input"), dict):
            nested = value["input"]
            if "contract_version" in nested or "run_id" in nested:
                value = nested
        return AgentPlatformRequest.model_validate(value)
    except (json.JSONDecodeError, TypeError, ValidationError) as error:
        raise ValueError("invalid Agent Platform request") from error


def _error_response(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code})


def create_agent_platform_app(
    executor: AgentPlatformExecutor | None = None,
    *,
    service_name: str = "claude-agent-platform-runtime",
) -> FastAPI:
    """Create an ASGI app without constructing Google clients at import time."""
    app = FastAPI(title=service_name)
    state: dict[str, AgentPlatformExecutor | None] = {"executor": executor}

    app.state.set_executor = lambda value: state.__setitem__("executor", value)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "contract_version": CONTRACT_VERSION}

    @app.post("/api/reasoning_engine")
    @app.post("/")
    async def query(request: Request) -> JSONResponse:
        try:
            payload = _safe_request(await request.body())
        except ValueError:
            return _error_response(400, "invalid_request")
        LOGGER.info(
            "agent_platform.request run_id=%s context=%s",
            payload.run_id,
            redact_context(payload.context),
        )
        current_executor = state["executor"]
        if current_executor is None:
            return _error_response(503, "runtime_not_configured")
        try:
            output = await current_executor(payload)
        except HostingError as error:
            LOGGER.warning(
                "agent_platform.failed run_id=%s code=%s retryable=%s",
                payload.run_id,
                error.code,
                error.retryable,
            )
            return _error_response(503 if error.retryable else 500, error.code)
        except Exception:
            LOGGER.exception("agent_platform.failed run_id=%s code=internal", payload.run_id)
            return _error_response(500, "internal")
        response = AgentPlatformResponse(
            run_id=payload.run_id,
            status="cancelled" if output is None else "completed",
            output=output,
        )
        return JSONResponse(status_code=200, content=response.model_dump(mode="json"))

    return app


app = create_agent_platform_app()


@app.on_event("startup")
async def configure_from_environment() -> None:
    """Build Google stores only in a configured container, never at import time."""
    import os

    if os.environ.get("AGENT_PLATFORM_AUTO_CONFIGURE") != "1":
        return
    required = ("FIRESTORE_DATABASE", "WORKSPACE_BUCKET")
    has_project = any(
        os.environ.get(name, "").strip()
        for name in ("GOOGLE_CLOUD_PROJECT", "ANTHROPIC_VERTEX_PROJECT_ID")
    )
    if not has_project or not all(os.environ.get(name, "").strip() for name in required):
        LOGGER.warning("agent_platform.startup.configuration_missing")
        return
    try:
        from .factory import GoogleCloudSettings, create_google_cloud_agent_platform_runtime

        settings = GoogleCloudSettings.from_environment()
        configure_agent_platform_executor(create_google_cloud_agent_platform_runtime(settings))
    except Exception:
        LOGGER.exception("agent_platform.startup.configuration_failed")
        raise


def configure_agent_platform_executor(executor: AgentPlatformExecutor) -> None:
    """Install the production executor after dependency composition."""
    app.state.set_executor(executor)
