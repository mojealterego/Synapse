from __future__ import annotations

from enum import StrEnum
import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ScenarioId(StrEnum):
    HARMONY = "HARMONY"
    SURGE = "SURGE"
    SURVIVAL = "SURVIVAL"


class Trigger(StrEnum):
    ALWAYS = "ALWAYS"
    ENERGY_ABOVE = "ENERGY_ABOVE"
    ENERGY_BELOW = "ENERGY_BELOW"
    NODE_CHANGED = "NODE_CHANGED"


class Effect(StrEnum):
    BOOST_TARGET = "BOOST_TARGET"
    TRANSFER_NEXT = "TRANSFER_NEXT"
    DRAIN_SOURCE = "DRAIN_SOURCE"
    INVERT_SOURCE = "INVERT_SOURCE"
    RESTORE_MEMORY = "RESTORE_MEMORY"
    SPREAD = "SPREAD"


class CommandType(StrEnum):
    ADD_RULE = "ADD_RULE"
    TOGGLE_RULE = "TOGGLE_RULE"
    DELETE_RULE = "DELETE_RULE"
    ADD_NODE = "ADD_NODE"
    RUN_CYCLE = "RUN_CYCLE"
    RESET_SCENARIO = "RESET_SCENARIO"
    TRANSFER_HOST = "TRANSFER_HOST"
    CLOSE_SESSION = "CLOSE_SESSION"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @staticmethod
    def validate_display_name(value: str) -> str:
        normalized = unicodedata.normalize("NFC", value).strip()
        if not normalized or len(normalized) > 32:
            raise ValueError("display_name must contain 1-32 characters")
        for character in normalized:
            codepoint = ord(character)
            if codepoint < 0x20 or 0x7F <= codepoint <= 0x9F or 0x202A <= codepoint <= 0x202E or 0x2066 <= codepoint <= 0x2069:
                raise ValueError("display_name contains a forbidden control or bidirectional formatting character")
        return normalized


class CreateSessionRequest(StrictModel):
    display_name: str = Field(min_length=1, max_length=32)
    scenario_id: ScenarioId = ScenarioId.HARMONY

    @field_validator("display_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return cls.validate_display_name(value)


class JoinSessionRequest(StrictModel):
    display_name: str = Field(min_length=1, max_length=32)

    @field_validator("display_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return cls.validate_display_name(value)


class RefreshSessionRequest(StrictModel):
    refresh_token: str = Field(min_length=40, max_length=256)


class CommandRequest(StrictModel):
    command_id: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")
    expected_version: int = Field(ge=1)
    type: CommandType
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("payload")
    @classmethod
    def bound_payload_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(str(value).encode("utf-8")) > 4096:
            raise ValueError("command payload exceeds 4096 bytes")
        return value


class PlayerView(StrictModel):
    id: str
    display_name: str
    role: str


class SessionEnvelope(StrictModel):
    session_id: str
    room_code: str
    version: int
    token: str
    role: str
    state: dict[str, Any]
    private_view: dict[str, Any]


class JoinEnvelope(StrictModel):
    session_id: str
    room_code: str
    version: int
    token: str
    role: str
    state: dict[str, Any]
    private_view: dict[str, Any]


class CommandEnvelope(StrictModel):
    session_id: str
    version: int
    state: dict[str, Any]
    private_view: dict[str, Any]
    duplicate: bool = False
