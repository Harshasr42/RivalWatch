"""Typed results and page statuses. I/O boundaries return Ok | Err instead of raising."""
from dataclasses import dataclass
from enum import StrEnum
from typing import Generic, TypeVar

T = TypeVar("T")


class PageStatus(StrEnum):
    OK = "ok"
    UNCHANGED = "unchanged"
    COLLECTION_FAILURE = "collection_failure"
    ROBOTS_BLOCKED = "robots_blocked"
    BLOCKED_BY_SITE = "blocked_by_site"  # 403 / bot challenge: never bypassed; use the browser-capture extension
    EXTRACTION_FAILURE = "extraction_failure"


@dataclass(frozen=True)
class Ok(Generic[T]):
    value: T


@dataclass(frozen=True)
class Err:
    kind: str  # a PageStatus value or a short error code
    reason: str


Result = Ok[T] | Err
