"""One validation finding: where in the rule document, and what is wrong."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationIssue:
    path: str
    message: str
