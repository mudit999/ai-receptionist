"""Brain endpoint: SSE format, tool loop, emergency guard, booking rules."""
import json
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.brain.llm import StreamEvent, ToolCall
from app.brain.router import build_router
from app.brain.store import TZ, SlotTaken, Store
from app.brain.tools import Tools


class FakeModel:
    """Scripted LLM: first round asks for a tool, second round speaks."""
    def __init__(self, rounds):
        self.rounds = list(rounds)
        self.seen = []

    async def stream(self, messages, tools):
        self.seen.append(messages)
        for ev in self.rounds.pop(0):
            yield ev


def next_open_day():
    d = date.today() + timedelta(days=1)
    while d.weekday() == 6:
        d += timedelta(days=1)
    return d


def make_client(model, tmp_path):
    store = Store(str(tmp_path / "t.db"))
    app = FastAPI()
    app.include_router(build_router(model, Tools(store), "k"))
    return TestClient(app), store


def sse_text(resp):
    lines = [l for l in resp.text.split("\n") if l.startswith("data: ")]
    assert lines[-1] == "data: [DONE]"
    out = ""
    for l in lines[:-1]:
        c = json.loads(l[6:])
        out += c["choices"][0]["delta"].get("content") or ""
    return out


def post(client, text, key="k", stream=True):
    return client.post("/llm/chat/completions", headers={"Authorization": f"Bearer {key}"},
                       json={"stream": stream, "messages": [{"role": "system", "content": "ignored"},
                                                            {"role": "user", "content": text}]})


def test_tool_loop_then_speech(tmp_path):
    day = next_open_day().isoformat()
    model = FakeModel([
        [StreamEvent(tool_calls=[ToolCall("c1", "check_availability",
                                          json.dumps({"doctor_id": "dr-sharma", "date": day}))])],
        [StreamEvent(text="सुबह दस बजे "), StreamEvent(text="खाली है।")],
    ])
    client, _ = make_client(model, tmp_path)
    r = post(client, "kal Dr Sharma ka time hai?")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert sse_text(r) == "सुबह दस बजे खाली है।"
    second_round = model.seen[1]
    assert second_round[0]["role"] == "system" and "ignored" not in second_round[0]["content"]
    tool_msg = second_round[-1]
    assert tool_msg["role"] == "tool" and "10:00" in tool_msg["content"]


def test_emergency_skips_llm(tmp_path):
    model = FakeModel([])
    client, _ = make_client(model, tmp_path)
    assert "108" in sse_text(post(client, "mere papa ko seene mein dard ho raha hai"))
    assert model.seen == []


def test_auth_and_streaming_required(tmp_path):
    client, _ = make_client(FakeModel([]), tmp_path)
    assert post(client, "hi", key="wrong").status_code == 401
    assert post(client, "hi", stream=False).status_code == 400


def test_no_double_booking_and_rebook_after_cancel(tmp_path):
    store = Store(str(tmp_path / "b.db"))
    slot = datetime.combine(next_open_day(), datetime.min.time(), TZ).replace(hour=10)
    bid = store.book("dr-sharma", slot, "Ravi", "9800000000")
    with pytest.raises(SlotTaken):
        store.book("dr-sharma", slot, "Asha", "9811111111")
    assert store.cancel(bid, "9800000000")
    store.book("dr-sharma", slot, "Asha", "9811111111")


def test_rejects_past_and_closed(tmp_path):
    store = Store(str(tmp_path / "c.db"))
    with pytest.raises(ValueError):
        store.book("dr-sharma", datetime.now(TZ) - timedelta(hours=1), "X", "1")
    sunday = date.today() + timedelta(days=(6 - date.today().weekday()) % 7 or 7)
    with pytest.raises(ValueError):
        store.book("dr-sharma", datetime.combine(sunday, datetime.min.time(), TZ).replace(hour=10), "X", "1")
    with pytest.raises(ValueError):   # 3 PM is between sessions
        store.book("dr-sharma", datetime.combine(next_open_day(), datetime.min.time(), TZ).replace(hour=15), "X", "1")


def test_backup_llm_answers_when_primary_fails(tmp_path):
    from app.brain.llm import FallbackModel

    class Broken:
        async def stream(self, messages, tools):
            raise RuntimeError("429 rate limit")
            yield  # pragma: no cover

    backup = FakeModel([[StreamEvent(text="जी, बताइए।")]])
    from tests.test_calls import make, say
    client, calls = make(FallbackModel(Broken(), backup), tmp_path)
    calls.start("call-1")
    assert sse_text(say(client, "नमस्ते")) == "जी, बताइए।"
    agent = [e for e in calls.events("call-1") if e["kind"] == "agent"][-1]["data"]
    assert agent["fallback"] == 1 and not [e for e in calls.events("call-1") if e["kind"] == "error"]


def test_provider_extra_on_tool_calls_is_sent_back(tmp_path):
    # Gemini rejects the next request unless each tool call's thought_signature is returned.
    import asyncio
    from app.brain import llm
    from app.brain.store import Store
    from app.brain.tools import Tools
    call = ToolCall("c1", "check_availability", json.dumps({"doctor_id": "dr-sharma", "date": next_open_day().isoformat()}),
                    extra={"google": {"thought_signature": "sig"}})
    model = FakeModel([[StreamEvent(tool_calls=[call])], [StreamEvent(text="ठीक है।")]])

    async def run():
        return [p async for p in llm.reply(model, Tools(Store(str(tmp_path / "x.db"))), [{"role": "user", "content": "hi"}])]
    asyncio.run(run())
    sent = model.seen[1][-2]["tool_calls"][0]
    assert sent["extra_content"] == {"google": {"thought_signature": "sig"}}
