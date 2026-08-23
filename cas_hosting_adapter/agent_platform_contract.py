"""Small, versioned and secret-free boundary for Agent Platform requests."""

from __future__ import annotations

import json
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CONTRACT_VERSION: Literal["1"] = "1"
MAX_CONTEXT_BYTES = 4096
MAX_CONTEXT_FIELDS = 4
MAX_CONTEXT_VALUE_LENGTH = 512
_SAFE_CONTEXT_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_SECRET_KEY = re.compile(r"(?:api[_-]?key|authorization|credential|password|secret|token)", re.I)


class AgentPlatformContext(BaseModel):
    """Optional correlation data allowed to cross the provider boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    trace_id: str | None = Field(default=None, min_length=1, max_length=128)
    caller: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="before")
    @classmethod
    def validate_keys_and_size(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        if len(value) > MAX_CONTEXT_FIELDS:
            raise ValueError("context has too many fields")
        for key, item in value.items():
            if not isinstance(key, str) or not _SAFE_CONTEXT_KEY.fullmatch(key):
                raise ValueError("context contains an invalid field")
            if _SECRET_KEY.search(key):
                raise ValueError("context must not contain secret-like fields")
            if not isinstance(item, str) or not item.strip():
                raise ValueError("context values must be non-empty strings")
            if len(item) > MAX_CONTEXT_VALUE_LENGTH:
                raise ValueError("context value is too large")
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        if len(encoded) > MAX_CONTEXT_BYTES:
            raise ValueError("context is too large")
        return value


class AgentPlatformRequest(BaseModel):
    """Input sent to the BYOC runtime and persisted by the query client."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_version: Literal["1"] = CONTRACT_VERSION
    run_id: UUID
    context: AgentPlatformContext | None = None

    @field_validator("contract_version", mode="before")
    @classmethod
    def reject_unsupported_version(cls, value: Any) -> Any:
        if value != CONTRACT_VERSION:
            raise ValueError(f"unsupported contract_version: {value}")
        return value


class AgentPlatformResponse(BaseModel):
    """Provider-neutral response returned after the durable run finishes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_version: Literal["1"] = CONTRACT_VERSION
    run_id: UUID
    status: Literal["accepted", "completed", "failed", "cancelled"]
    output: str | None = None
    error_code: str | None = None


def query_payload(request: AgentPlatformRequest) -> dict[str, Any]:
    """Return the minimal query body; prompts and workspace data never cross it."""
    payload: dict[str, Any] = {
        "contract_version": request.contract_version,
        "run_id": str(request.run_id),
    }
    if request.context is not None:
        context = request.context.model_dump(exclude_none=True)
        if context:
            payload["context"] = context
    return payload


def redact_context(value: object) -> dict[str, str]:
    """Allow-list context for structured logs without exposing arbitrary values."""
    if not isinstance(value, AgentPlatformContext):
        return {}
    return {
        key: item
        for key, item in value.model_dump(exclude_none=True).items()
        if key in {"trace_id", "caller"} and isinstance(item, str)
    }
