"""Pydantic models used for request and response payloads.

The assignment defines a webhook payload comprising a message ID,
sender, recipient, timestamp and optional text.  We rely on Pydantic
validation to enforce the required shapes and raise 422 errors when
payloads do not conform.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, validator


class WebhookMessage(BaseModel):
    """Schema for inbound webhook messages.

    The ``from`` field is renamed to ``from_`` because ``from`` is a
    reserved keyword in Python.  Pydantic will automatically populate
    ``from_`` from a JSON payload containing ``"from"`` thanks to the
    alias definition.  Similarly we map the JSON ``to`` field onto
    ``to`` directly.
    """

    message_id: str = Field(..., description="Unique identifier for the message")
    from_: str = Field(..., alias="from", description="E.164 formatted sender phone number")
    to: str = Field(..., description="E.164 formatted recipient phone number")
    ts: str = Field(..., description="ISO‑8601 timestamp with Z suffix")
    text: Optional[str] = Field(default=None, description="Optional message body")

    @validator("message_id")
    def validate_message_id(cls, v: str) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("message_id must be a non-empty string")
        return v

    @staticmethod
    def _validate_e164(value: str, field_name: str) -> str:
        if not value.startswith("+") or not value[1:].isdigit():
            raise ValueError(f"{field_name} must start with '+' and contain digits only")
        return value

    @validator("from_")
    def validate_from(cls, v: str) -> str:
        return cls._validate_e164(v, "from")

    @validator("to")
    def validate_to(cls, v: str) -> str:
        return cls._validate_e164(v, "to")

    @validator("ts")
    def validate_ts(cls, v: str) -> str:
        try:
            # Accept only UTC timestamps ending with Z; microseconds are
            # permitted but ignored
            datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            raise ValueError("ts must be an ISO-8601 UTC string with a Z suffix")
        return v

    @validator("text")
    def validate_text(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 4096:
            raise ValueError("text must not exceed 4096 characters")
        return v

    class Config:
        allow_population_by_field_name = True
        anystr_strip_whitespace = True
        json_schema_extra = {
            "example": {
                "message_id": "m1",
                "from": "+919876543210",
                "to": "+14155550100",
                "ts": "2025-01-15T10:00:00Z",
                "text": "Hello"
            }
        }