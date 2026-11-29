"""Pydantic schema for what Gemini must return for one note.

Every field is required (nullable where the note may not say). With no defaults
the model has to answer every field explicitly, which discourages omissions.
"""
from typing import Literal, Optional

from pydantic import BaseModel, field_validator

ActionKind = Literal["promised_to_customer", "internal_todo", "customer_to_do"]


def _blank_to_none(value):
    if value is None:
        return None
    value = value.strip()
    return value or None


class Statement(BaseModel):
    text: str
    evidence: str


class ActionItem(BaseModel):
    description: str
    kind: ActionKind
    deadline_phrase: Optional[str]
    evidence: str

    @field_validator("deadline_phrase")
    @classmethod
    def _clean_deadline(cls, value):
        return _blank_to_none(value)


class EvidenceItem(BaseModel):
    field: str
    quote: str


class NoteExtraction(BaseModel):
    person_name: Optional[str]
    company_name: Optional[str]
    role_title: Optional[str]
    conversation_topic: Optional[str]
    customer_requests: list[Statement]
    budget_statements: list[str]
    action_items: list[ActionItem]
    urgency: Optional[Literal["high", "medium", "low"]]
    urgency_evidence: Optional[str]
    follow_up: Literal["yes", "no", "unclear"]
    follow_up_evidence: Optional[str]
    needs_human_review: bool
    review_reasons: list[str]
    evidence: list[EvidenceItem]

    @field_validator(
        "person_name", "company_name", "role_title", "conversation_topic",
        "urgency_evidence", "follow_up_evidence",
    )
    @classmethod
    def _clean_optional_text(cls, value):
        return _blank_to_none(value)