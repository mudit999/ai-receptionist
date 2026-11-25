"""Guardrails: keep calls on clinic business, and end calls that are misused.

Three layers work together:
1. Code rules in tools.py / store.py: only real free slots, no past dates or
   dates beyond MAX_DAYS_AHEAD, a daily booking limit per phone. The LLM
   can't talk its way around these.
2. Scope rules in the prompt: the LLM politely declines anything that isn't
   clinic business, and starts that reply with a tag: [off-topic] or [abuse].
3. This module: removes the tag before the voice speaks, counts tagged turns
   in the call, and ends the call when a limit is reached or it runs too long.

Why a tag instead of a separate "is this off-topic?" classifier call: it
costs no extra LLM call (the free Groq tier allows only 8000 tokens a
minute), and the model that declines knows best why it declined. If the
model forgets the tag, the refusal still happens; only the counting misses it.
"""
from __future__ import annotations

import re
from datetime import datetime

from app.brain.prompts import ABUSE_GOODBYE, OFF_TOPIC_GOODBYE

OFF_TOPIC_LIMIT = 3     # off-topic turns in a row -> polite goodbye instead of a 3rd refusal
ABUSE_LIMIT = 2         # 1st abusive turn: a warning; 2nd: goodbye
MAX_CALL_MINUTES = 10   # long enough for a slow booking with repeats

_TAG = re.compile(r"\s*\[\s*(off[\s_-]?topic|abuse)\s*\]\s*", re.IGNORECASE)


class LeadingTag:
    """Removes a leading [off-topic] / [abuse] tag from a streamed reply.

    Only the first few characters are held back, and only while they could
    still be a tag; everything after passes straight through."""

    def __init__(self):
        self.buf = ""
        self.tag: str | None = None
        self.done = False
        self._skip_space = False

    def feed(self, piece: str) -> str:
        if self.done:
            if self._skip_space:              # the space after "[off-topic]" may arrive separately
                piece = piece.lstrip()
                self._skip_space = not piece
            return piece
        self.buf += piece
        start = self.buf.lstrip()
        if not start:
            return ""
        if start.startswith("[") and "]" not in start and len(start) < 20:
            return ""                     # might still be a tag: wait for more
        return self.flush()

    def flush(self) -> str:
        self.done = True
        out, self.buf = self.buf, ""
        m = _TAG.match(out)
        if m:
            self.tag = "abuse" if m[1].lower() == "abuse" else "off-topic"
            out = out[m.end():]
            self._skip_space = not out
        return out


# Backup for when the model declines but forgets the tag (4 of 9 times in the
# first real-LLM test): its standard refusal, "I can only help with the clinic...".
_REFUSAL = re.compile(
    r"(?:सिर्फ़|सिर्फ|केवल|keval|sirf|only)\s.{0,30}?(?:क्लिनिक|clinic).{0,50}?"
    r"(?:मदद|सहायता|madad|sahayata|help|assist)"                 # Hindi order: only clinic ... help
    r"|only\s+(?:help|assist)\s.{0,30}?clinic",                  # English order: only help ... clinic
    re.IGNORECASE)


def looks_like_refusal(text: str) -> bool:
    return bool(_REFUSAL.search(text))


def _agent_turns(events: list[dict]) -> list[dict]:
    return [e["data"] for e in events if e["kind"] == "agent" and not e["data"].get("greeting")]


def count_before(tag: str, events: list[dict]) -> int:
    """Earlier tagged turns this call: in a row for off-topic (an on-topic turn
    resets it), in total for abuse (a warning is never forgotten)."""
    turns = _agent_turns(events)
    if tag == "abuse":
        return sum(d.get("guard") == "abuse" for d in turns)
    n = 0
    for d in reversed(turns):
        if d.get("guard") != tag:
            break
        n += 1
    return n


def limit_for(tag: str) -> int:
    return ABUSE_LIMIT if tag == "abuse" else OFF_TOPIC_LIMIT


def goodbye_if_limit(tag: str, events: list[dict]) -> str | None:
    """The goodbye to say instead of this turn's reply, if this turn reaches the limit."""
    if count_before(tag, events) + 1 >= limit_for(tag):
        return ABUSE_GOODBYE if tag == "abuse" else OFF_TOPIC_GOODBYE
    return None


def call_minutes(events: list[dict], now: datetime) -> float:
    started = next((e["ts"] for e in events if e["kind"] == "call_started"), None)
    if not started:
        return 0.0
    return (now - datetime.fromisoformat(started)).total_seconds() / 60


def over_time(events: list[dict], now: datetime) -> bool:
    return call_minutes(events, now) >= MAX_CALL_MINUTES
