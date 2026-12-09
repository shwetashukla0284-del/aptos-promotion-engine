from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class RuleCreateRequest(BaseModel):
    rule_code: str
    name: str
    rule_type: str
    definition: dict[str, Any]
    priority: int = 0
    exclusivity_group: str | None = None
    stackable: bool = False
    nth_visit: int | None = None
    cooldown_days: int | None = None
    max_uses_per_customer: int | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None


class RuleOut(BaseModel):
    id: int
    rule_code: str
    version_number: int
    status: str
    name: str
    rule_type: str
    priority: int
    exclusivity_group: str | None
    stackable: bool
    definition: dict[str, Any]

    model_config = ConfigDict(from_attributes=True)


class PublishRequest(BaseModel):
    rule_codes: list[str] | None = None  # None = publish all current drafts
    note: str | None = None


class PublishResponse(BaseModel):
    rule_set_version_id: int
    published_rule_codes: list[str]
