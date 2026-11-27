"""Turning a message into one of the three actions, or nothing (D107, docs/27 section 3).

Pure functions. The message is untrusted text: it is normalised and compared with words the user
wrote. Nothing in it is executed, and there are no regular expressions from either side.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.signals.sources import ENTER_LONG, ENTER_SHORT, EXIT

MAX_WORDS = 20
MAX_WORD = 60
MAX_TEXT = 4096

MATCHED = "matched"
NO_TEXT = "no_text"
EDITED_SKIPPED = "edited_skipped"
FORWARDED_SKIPPED = "forwarded_skipped"
IGNORED = "ignored"
SYMBOL_MISSING = "symbol_missing"
AMBIGUOUS = "ambiguous"
NO_MATCH = "no_match"


def tokens(text: str) -> list[str]:
    """Case-folded words. Every character that is not a letter or a digit separates words."""
    folded = unicodedata.normalize("NFKC", text[:MAX_TEXT]).casefold()
    return "".join(ch if ch.isalnum() else " " for ch in folded).split()


def _keyword(raw: str) -> tuple[str, ...]:
    """A keyword as words. A trailing `*` on a word is kept: it means "starts with"."""
    folded = unicodedata.normalize("NFKC", raw).casefold()
    words = "".join(ch if ch.isalnum() or ch == "*" else " " for ch in folded).split()
    return tuple(w for w in words if w.strip("*"))


def _word_matches(pattern: str, word: str) -> bool:
    if pattern.endswith("*"):
        return word.startswith(pattern.rstrip("*"))
    return word == pattern


def contains(words: list[str], keyword: str) -> bool:
    """Whether the keyword's words appear in `words`, whole and in order, next to each other."""
    pattern = _keyword(keyword)
    if not pattern:
        return False
    width = len(pattern)
    return any(
        all(_word_matches(pattern[k], words[start + k]) for k in range(width))
        for start in range(len(words) - width + 1)
    )


def _clean_list(values: list[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        word = " ".join(str(value).split())
        if not word:
            continue
        if len(word) > MAX_WORD:
            raise ValueError(f"a keyword may be at most {MAX_WORD} characters")
        if "*" in word.replace("* ", " ").rstrip("*"):
            raise ValueError("* is allowed only at the end of a word")
        if not _keyword(word) or any(not w.strip("*") for w in word.split()):
            raise ValueError(f"keyword {word!r} has no letters or digits")
        if word.casefold() not in {o.casefold() for o in out}:
            out.append(word)
    if len(out) > MAX_WORDS:
        raise ValueError(f"at most {MAX_WORDS} keywords in one list")
    return out


class ParseRules(BaseModel):
    """The user's rules for one signal link."""

    model_config = ConfigDict(extra="forbid")
    enter_long: list[str] = Field(default_factory=list)
    enter_short: list[str] = Field(default_factory=list)
    exit: list[str] = Field(default_factory=list)
    symbol_words: list[str] = Field(default_factory=list)
    ignore_words: list[str] = Field(default_factory=list)
    count_edited: bool = False
    count_forwarded: bool = False
    ai_parse: bool = False

    @field_validator("enter_long", "enter_short", "exit", "symbol_words", "ignore_words")
    @classmethod
    def _lists(cls, values: list[str]) -> list[str]:
        return _clean_list(values)

    @model_validator(mode="after")
    def _something_to_match(self) -> ParseRules:
        if not (self.enter_long or self.enter_short or self.exit or self.ai_parse):
            raise ValueError("give at least one keyword for enter long, enter short or exit")
        return self

    def by_action(self) -> dict[str, list[str]]:
        return {ENTER_LONG: self.enter_long, ENTER_SHORT: self.enter_short, EXIT: self.exit}


@dataclass(frozen=True)
class ParseResult:
    outcome: str
    action: str | None = None
    matched: tuple[str, ...] = ()  # the user's keywords that were found
    detail: str = ""

    def to_public(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "action": self.action,
            "matched": list(self.matched),
            "detail": self.detail,
            "would_create_signal": self.action is not None,
        }


def parse(
    rules: ParseRules, text: str, *, edited: bool = False, forwarded: bool = False
) -> ParseResult:
    """What a message would become under the rules. Never guesses between two actions."""
    words = tokens(text)
    if not words:
        return ParseResult(NO_TEXT, detail="the message has no text")
    if edited and not rules.count_edited:
        return ParseResult(EDITED_SKIPPED, detail="edited messages are not counted for this link")
    if forwarded and not rules.count_forwarded:
        return ParseResult(
            FORWARDED_SKIPPED, detail="forwarded messages are not counted for this link"
        )
    ignore = tuple(w for w in rules.ignore_words if contains(words, w))
    if ignore:
        return ParseResult(IGNORED, matched=ignore, detail="an ignore word is in the message")
    if rules.symbol_words and not any(contains(words, w) for w in rules.symbol_words):
        return ParseResult(SYMBOL_MISSING, detail="none of the symbol words is in the message")
    found = {
        action: tuple(w for w in keywords if contains(words, w))
        for action, keywords in rules.by_action().items()
    }
    hits = {action: matched for action, matched in found.items() if matched}
    if len(hits) == 1:
        action, matched = next(iter(hits.items()))
        return ParseResult(MATCHED, action=action, matched=matched)
    if len(hits) > 1:
        return ParseResult(
            AMBIGUOUS,
            matched=tuple(w for matched in hits.values() for w in matched),
            detail="keywords of more than one action are in the message: " + ", ".join(hits),
        )
    return ParseResult(NO_MATCH, detail="no keyword is in the message")
