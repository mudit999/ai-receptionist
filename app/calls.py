"""Call log: every call's events, saved to SQLite and pushed live to the console.

Why this lives on our server (not in the voice platform)
--------------------------------------------------------
The brain already sees every caller sentence, every tool call and every reply.
Recording them here means the console works the same whether the caller came
from the browser test page or, later, from a real phone line, and whichever
voice platform carries the audio.

Event kinds (the `data` dict differs per kind):
  call_started  {platform, stt, tts}
  agent         {text, first_token_ms?, greeting?}   what the agent said
  caller        {text}                               what STT heard
  tool          {name, args, result}                 a tool the brain ran
  emergency     {text}                               the safety guard fired
  error         {message}                            the brain failed this turn
  call_ended    {}

Privacy (DPDP Act): transcripts contain patient speech. Only text is stored,
never audio. receptionist.db is committed for now because every call in it is
fake test data; before any real call, stop committing it (add *.db to .gitignore).
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime
from typing import Any, AsyncIterator

from app.brain.store import TZ

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY,               -- the platform session id
    started_at TEXT NOT NULL,
    ended_at TEXT
);
CREATE TABLE IF NOT EXISTS call_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT NOT NULL REFERENCES calls(id),
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    data TEXT NOT NULL                 -- JSON
);
CREATE INDEX IF NOT EXISTS call_events_by_call ON call_events (call_id, id);
"""


class CallLog:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # Live listeners per call. Each console tab gets its own queue.
        self._subscribers: dict[str, set[asyncio.Queue]] = {}

    # -- writing ------------------------------------------------------------
    def start(self, call_id: str, **data: Any) -> None:
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO calls (id, started_at) VALUES (?, ?)",
                            (call_id, _now()))
        self.emit(call_id, "call_started", **data)

    def end(self, call_id: str) -> None:
        with self.db:
            self.db.execute("UPDATE calls SET ended_at=? WHERE id=? AND ended_at IS NULL",
                            (_now(), call_id))
        self.emit(call_id, "call_ended")

    def emit(self, call_id: str, kind: str, **data: Any) -> dict:
        ts = _now()
        with self.db:
            cur = self.db.execute(
                "INSERT INTO call_events (call_id, ts, kind, data) VALUES (?,?,?,?)",
                (call_id, ts, kind, json.dumps(data, ensure_ascii=False)),
            )
        event = {"id": cur.lastrowid, "call_id": call_id, "ts": ts, "kind": kind, "data": data}
        for q in self._subscribers.get(call_id, ()):
            q.put_nowait(event)
        return event

    def publish(self, call_id: str, kind: str, **data: Any) -> None:
        """Live-only event (not saved): e.g. the agent's reply as it is being
        written. The saved final event replaces it in the console."""
        event = {"id": None, "call_id": call_id, "ts": _now(), "kind": kind, "data": data}
        for q in self._subscribers.get(call_id, ()):
            q.put_nowait(event)

    # -- reading ------------------------------------------------------------
    def latest_active(self) -> str | None:
        """The most recent call that hasn't ended. Used when the platform's
        request doesn't say which call it belongs to (see router.py)."""
        row = self.db.execute(
            "SELECT id FROM calls WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        return row["id"] if row else None

    def events(self, call_id: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT id, call_id, ts, kind, data FROM call_events WHERE call_id=? ORDER BY id",
            (call_id,),
        ).fetchall()
        return [{**dict(r), "data": json.loads(r["data"])} for r in rows]

    async def follow(self, call_id: str) -> AsyncIterator[dict]:
        """Past events first, then new ones as they happen, until the call ends."""
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.setdefault(call_id, set()).add(q)   # subscribe before reading history
        try:
            seen = 0
            for ev in self.events(call_id):
                seen = ev["id"]
                yield ev
                if ev["kind"] == "call_ended":
                    return
            while True:
                ev = await q.get()
                if ev["id"] is not None and ev["id"] <= seen:   # already sent as history
                    continue
                yield ev
                if ev["kind"] == "call_ended":
                    return
        finally:
            subs = self._subscribers.get(call_id, set())
            subs.discard(q)
            if not subs:
                self._subscribers.pop(call_id, None)


def _now() -> str:
    return datetime.now(TZ).isoformat(timespec="milliseconds")
