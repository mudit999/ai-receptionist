"""The console feed: brain turns are recorded as call events."""
import asyncio
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.brain.llm import StreamEvent, ToolCall
from app.brain.router import build_router
from app.brain.store import Store
from app.brain.tools import Tools
from app.calls import CallLog
from app.providers.registry import build_agent_spec
from tests.test_brain import FakeModel, next_open_day


def make(model, tmp_path):
    db = str(tmp_path / "t.db")
    calls = CallLog(db)
    app = FastAPI()
    app.include_router(build_router(model, Tools(Store(db)), "k", calls))
    return TestClient(app), calls


def say(client, text, call="call-1"):
    url = "/llm/chat/completions" + (f"?call={call}" if call else "")
    return client.post(url, headers={"Authorization": "Bearer k"},
                       json={"stream": True, "messages": [{"role": "user", "content": text}]})


def visible(calls, call_id="call-1"):
    """Events without the raw "request" records (those are for debugging only)."""
    return [e for e in calls.events(call_id) if e["kind"] != "request"]


def kinds(calls, call_id="call-1"):
    return [e["kind"] for e in visible(calls, call_id)]


def test_turn_with_tool_is_recorded(tmp_path):
    day = next_open_day().isoformat()
    model = FakeModel([
        [StreamEvent(tool_calls=[ToolCall("c1", "check_availability",
                                          json.dumps({"doctor_id": "dr-sharma", "date": day}))])],
        [StreamEvent(text="दस बजे "), StreamEvent(text="खाली है।")],
    ])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    say(client, "kal ka time?")
    evs = visible(calls)
    assert [e["kind"] for e in evs] == ["call_started", "caller", "tool", "agent"]
    assert evs[1]["data"]["text"] == "kal ka time?"
    assert evs[2]["data"]["name"] == "check_availability"
    assert "10:00" in evs[2]["data"]["result"]["suggest"]             # stored as JSON, not a string
    assert evs[3]["data"]["text"] == "दस बजे खाली है।"
    assert evs[3]["data"]["interrupted"] is False


def test_emergency_is_recorded(tmp_path):
    client, calls = make(FakeModel([]), tmp_path)
    calls.start("call-1")
    say(client, "seene mein dard hai")
    assert kinds(calls) == ["call_started", "caller", "emergency", "agent"]


def test_missing_call_id_falls_back_to_running_call(tmp_path):
    client, calls = make(FakeModel([]), tmp_path)
    calls.start("old"); calls.end("old")
    calls.start("call-1")
    say(client, "seene mein dard hai", call=None)
    assert "emergency" in kinds(calls, "call-1")
    assert "emergency" not in kinds(calls, "old")


def test_follow_replays_history_then_live_until_end(tmp_path):
    calls = CallLog(str(tmp_path / "f.db"))
    calls.start("c")
    calls.emit("c", "caller", text="hello")

    async def run():
        got = []
        async def reader():
            async for ev in calls.follow("c"):
                got.append(ev["kind"])
        task = asyncio.create_task(reader())
        await asyncio.sleep(0.01)
        calls.emit("c", "agent", text="hi")
        calls.end("c")
        await asyncio.wait_for(task, 1)
        return got

    assert asyncio.run(run()) == ["call_started", "caller", "agent", "call_ended"]


def test_brain_url_carries_call_id():
    from dataclasses import replace
    from app.config import settings
    s = replace(settings, public_base_url="https://pub", murf_api_key="m", murf_voice_id="v")
    spec = build_agent_spec(s, call_id="call-abc")
    assert spec.brain.url == "https://pub/llm/chat/completions?call=call-abc"
    assert spec.name == "receptionist-call-abc"     # unique per call: a leftover agent can't block a new call


# ---- fixes from the 20 Nov test call ------------------------------------------

def test_blank_turn_is_ignored_without_calling_llm(tmp_path):
    model = FakeModel([])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    r = client.post("/llm/chat/completions?call=call-1", headers={"Authorization": "Bearer k"},
                    json={"stream": True, "messages": [
                        {"role": "assistant", "content": "नमस्ते"},
                        {"role": "user", "content": "kal ka time?"},
                        {"role": "assistant", "content": "किस डॉक्टर से?"},
                        {"role": "user", "content": ""}]})          # blank: must NOT re-answer "kal ka time?"
    assert r.status_code == 200 and model.seen == []
    assert "ignored" in kinds(calls) and "caller" not in kinds(calls)


def test_reply_is_capped(tmp_path):
    long = "पहला वाक्य। दूसरा वाक्य? तीसरा वाक्य। चौथा वाक्य। पाँचवाँ।"
    client, calls = make(FakeModel([[StreamEvent(text=long[:15]), StreamEvent(text=long[15:])]]), tmp_path)
    calls.start("call-1")
    from tests.test_brain import sse_text
    spoken = sse_text(say(client, "hello"))
    assert spoken == "पहला वाक्य। दूसरा वाक्य? तीसरा वाक्य।"
    agent = [e for e in calls.events("call-1") if e["kind"] == "agent"][-1]["data"]
    assert agent["capped"] is True and agent["text"] == spoken


def test_doctor_abbreviation_is_not_a_sentence_end():
    from app.brain.router import _cut_after_sentences
    assert _cut_after_sentences("डॉ. शर्मा और Dr. Mehta हैं। ठीक?", 3) is None


def test_agora_turn_detection_settings():
    from app.providers.platforms.agora import build_join_body
    from tests.test_agora_payload import spec
    td = build_join_body("c", "t", spec())["properties"]["turn_detection"]["config"]
    assert td["end_of_speech"] == {"mode": "vad", "vad_config": {"silence_duration_ms": 1000}}
    assert td["start_of_speech"]["vad_config"]["speaking_interrupt_duration_ms"] == 400


def test_live_partial_events_reach_console_but_are_not_saved(tmp_path):
    calls = CallLog(str(tmp_path / "p.db"))
    calls.start("c")

    async def run():
        got = []
        async def reader():
            async for ev in calls.follow("c"):
                got.append((ev["kind"], ev["id"]))
        task = asyncio.create_task(reader())
        await asyncio.sleep(0.01)
        calls.publish("c", "agent_partial", display="Kis doctor")
        calls.emit("c", "agent", text="किस डॉक्टर से?")
        calls.end("c")
        await asyncio.wait_for(task, 1)
        return got

    got = asyncio.run(run())
    assert ("agent_partial", None) in got                       # live, no id
    assert "agent_partial" not in [e["kind"] for e in calls.events("c")]   # not saved
