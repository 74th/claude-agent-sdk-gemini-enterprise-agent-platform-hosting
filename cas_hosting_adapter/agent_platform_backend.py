"""Agent Platform long-running query adapter for the common execution port."""

from __future__ import annotations

import json
from threading import Lock
from typing import Any, Protocol
from uuid import UUID

from .agent_platform_contract import AgentPlatformRequest, query_payload
from .errors import (
    ConfigurationError,
    ExecutionNotFoundError,
    ExecutionPermissionError,
    ExecutionQuotaError,
    ExecutionTemporaryError,
    ValidationError,
)
from .models import ExecutionReference, ExecutionState


class AgentPlatformQueryClient(Protocol):
    def start_query(
        self, *, agent_resource: str, payload: dict[str, Any], idempotency_key: str
    ) -> object: ...

    def get_query(self, *, name: str) -> object: ...

    def cancel_query(self, *, name: str) -> object: ...

    def find_query(self, *, agent_resource: str, idempotency_key: str) -> object | None: ...


class GoogleAgentPlatformQueryClient:
    """Keep Agent Platform SDK objects inside the provider boundary."""

    def __init__(self, client: Any) -> None:
        self._client = client

    @property
    def _engines(self) -> Any:
        return self._client.agent_engines

    def start_query(
        self, *, agent_resource: str, payload: dict[str, Any], idempotency_key: str
    ) -> object:
        # ``query`` is deliberately a JSON string: Agent Platform's query-job
        # endpoint stores this value in its input object before invoking BYOC.
        config = {
            "query": json.dumps({"input": payload}, separators=(",", ":")),
            "request_id": idempotency_key,
        }
        return self._engines.run_query_job(name=agent_resource, config=config)

    def get_query(self, *, name: str) -> object:
        return self._engines.check_query_job(name=name, config={"retrieve_result": False})

    def cancel_query(self, *, name: str) -> object:
        return self._engines.cancel_query_job(name=name, config={"operation_name": name})

    def find_query(self, *, agent_resource: str, idempotency_key: str) -> object | None:
        # The public SDK does not expose a provider-independent list/filter
        # operation. A deployment may provide one; otherwise durable Firestore
        # references and the deterministic request key still provide the normal
        # idempotency path.
        finder = getattr(self._engines, "find_query", None)
        if callable(finder):
            return finder(name=agent_resource, idempotency_key=idempotency_key)  # type: ignore[no-any-return]
        return None


class GoogleAgentPlatformRestQueryClient:
    """Dependency-light asyncQuery client used by deployed frontends."""

    def __init__(self, *, project: str, region: str, bucket: Any) -> None:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        self._session = AuthorizedSession(credentials)  # type: ignore[no-untyped-call]
        self._region = region
        self._bucket = bucket

    def _base(self) -> str:
        return f"https://{self._region}-aiplatform.googleapis.com/v1"

    def start_query(
        self, *, agent_resource: str, payload: dict[str, Any], idempotency_key: str
    ) -> object:
        input_name = f"agent-platform/{idempotency_key}/input.json"
        output_name = f"agent-platform/{idempotency_key}/output.json"
        self._bucket.blob(input_name).upload_from_string(
            json.dumps({"input": payload}, separators=(",", ":")),
            content_type="application/json",
        )
        response = self._session.post(
            f"{self._base()}/{agent_resource}:asyncQuery",
            json={
                "inputGcsUri": f"gs://{self._bucket.name}/{input_name}",
                "outputGcsUri": f"gs://{self._bucket.name}/{output_name}",
            },
            timeout=120,
        )
        if not response.ok:
            raise RuntimeError(f"Agent Platform asyncQuery failed (HTTP {response.status_code})")
        return response.json()

    def get_query(self, *, name: str) -> object:
        response = self._session.get(f"{self._base()}/{name}", timeout=120)
        if response.status_code == 404:
            raise RuntimeError("Agent Platform query not found")
        if not response.ok:
            raise RuntimeError(f"Agent Platform query lookup failed (HTTP {response.status_code})")
        value = response.json()
        if value.get("done"):
            return {"state": "FAILED" if value.get("error") else "SUCCEEDED", **value}
        return {"state": "RUNNING", **value}

    def cancel_query(self, *, name: str) -> object:
        agent_resource = name.split("/operations/", 1)[0]
        response = self._session.post(
            f"{self._base()}/{agent_resource}:cancelAsyncQuery",
            json={"operationName": name},
            timeout=120,
        )
        if not response.ok:
            raise RuntimeError(
                f"Agent Platform query cancellation failed (HTTP {response.status_code})"
            )
        return {"state": "CANCELLED", **response.json()}

    def find_query(self, *, agent_resource: str, idempotency_key: str) -> object | None:
        return None


class AgentPlatformBackend:
    """One deterministic Agent Platform query per durable run."""

    backend_name = "agent_platform"

    def __init__(
        self,
        client: AgentPlatformQueryClient,
        *,
        agent_resource: str,
    ) -> None:
        if not agent_resource.strip() or not agent_resource.startswith("projects/"):
            raise ConfigurationError("agent_resource must be a full Agent Platform resource name")
        self._client = client
        self._agent_resource = agent_resource.rstrip("/")
        self._references_by_run: dict[UUID, ExecutionReference] = {}
        self._lock = Lock()

    @staticmethod
    def idempotency_key(run_id: UUID) -> str:
        return f"cas-agent-platform-{run_id.hex}"

    def start(self, run_id: UUID) -> ExecutionReference:
        with self._lock:
            existing = self._references_by_run.get(run_id)
            if existing is not None:
                return existing
            key = self.idempotency_key(run_id)
            try:
                found = self._client.find_query(
                    agent_resource=self._agent_resource, idempotency_key=key
                )
                response = found or self._client.start_query(
                    agent_resource=self._agent_resource,
                    payload=query_payload(AgentPlatformRequest(run_id=run_id)),
                    idempotency_key=key,
                )
                name = _resource_name(response)
                if not name:
                    raise ExecutionTemporaryError("Agent Platform query returned no resource name")
            except Exception as error:
                if isinstance(error, (ExecutionTemporaryError, ValidationError)):
                    raise
                raise _map_agent_platform_error(
                    error, "Agent Platform query start failed"
                ) from error
            reference = ExecutionReference(
                backend=self.backend_name,
                name=name,
                identity=key,
            )
            self._references_by_run[run_id] = reference
            return reference

    def get(self, reference: ExecutionReference) -> ExecutionState:
        self._validate_reference(reference)
        try:
            return normalize_agent_platform_state(self._client.get_query(name=reference.name))
        except Exception as error:
            if isinstance(error, ExecutionTemporaryError):
                raise
            raise _map_agent_platform_error(error, "Agent Platform query get failed") from error

    def cancel(self, reference: ExecutionReference) -> ExecutionState:
        self._validate_reference(reference)
        current = self.get(reference)
        if current in {
            ExecutionState.SUCCEEDED,
            ExecutionState.FAILED,
            ExecutionState.CANCELLED,
        }:
            return current
        try:
            result = self._client.cancel_query(name=reference.name)
            if result is None:
                return ExecutionState.CANCELLED
            state = normalize_agent_platform_state(result)
            return (
                ExecutionState.CANCELLED
                if state
                in {
                    ExecutionState.PENDING,
                    ExecutionState.RUNNING,
                }
                else state
            )
        except Exception as error:
            if _is_not_found(error):
                # A query that disappeared after an active read is not a
                # successful cancellation; reconciliation can classify it.
                raise ExecutionNotFoundError("Agent Platform query disappeared") from error
            raise _map_agent_platform_error(error, "Agent Platform query cancel failed") from error

    @staticmethod
    def _validate_reference(reference: ExecutionReference) -> None:
        if reference.backend != AgentPlatformBackend.backend_name:
            raise ValidationError("Agent Platform backend received another backend reference")


def normalize_agent_platform_state(value: Any) -> ExecutionState:
    """Map SDK/query-job states without exposing provider types."""
    status = _value(value, "status", value)
    raw = _value(status, "state", None) or _value(status, "status", "")
    state = _enum_name(raw)
    if state in {"QUEUED", "WAITING", "PENDING", "SCHEDULED", "CREATED"}:
        return ExecutionState.PENDING
    if state in {"RUNNING", "ACTIVE", "IN_PROGRESS", "PROCESSING"}:
        return ExecutionState.RUNNING
    if state in {"SUCCEEDED", "SUCCESS", "COMPLETED", "DONE"}:
        return ExecutionState.SUCCEEDED
    if state in {"FAILED", "ERROR"}:
        return ExecutionState.FAILED
    if state in {"CANCELLED", "CANCELED", "CANCEL_REQUESTED"}:
        return ExecutionState.CANCELLED
    raise ExecutionTemporaryError(f"unknown Agent Platform query state: {state or '<empty>'}")


def _resource_name(value: Any) -> str | None:
    for key in ("name", "job_name", "operation_name", "query_name"):
        candidate = _value(value, key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    return None


def _value(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(key, default)
    return getattr(value, key, default)


def _enum_name(value: Any) -> str:
    return str(getattr(value, "name", value)).rsplit(".", 1)[-1].upper()


def _is_not_found(error: Exception) -> bool:
    return "NOT_FOUND" in _error_text(error) or "not found" in str(error).lower()


def _error_text(error: Exception) -> str:
    code = getattr(error, "code", None)
    return str(getattr(code, "name", code)).upper()


def _map_agent_platform_error(error: Exception, message: str) -> Exception:
    text = f"{_error_text(error)} {str(error).upper()}"
    if "PERMISSION_DENIED" in text or "FORBIDDEN" in text or "403" in text:
        return ExecutionPermissionError(message)
    if "NOT_FOUND" in text or "404" in text:
        return ExecutionNotFoundError(message)
    if "QUOTA" in text or "RESOURCE_EXHAUSTED" in text or "429" in text:
        return ExecutionQuotaError(message)
    if any(token in text for token in ("UNAVAILABLE", "DEADLINE", "TIMEOUT", "503", "500")):
        return ExecutionTemporaryError(message)
    return ExecutionTemporaryError(message)
