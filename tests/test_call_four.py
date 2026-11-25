"""Fixes from the fourth test call (20 Nov, call-8cdcceb56d3e): doctors named
without speciality, wrong/invented times, the rate limit that ended the call.
The LLM now writes digits; our code speaks them in Hindi."""
import json

import pytest

from app.brain.llm import StreamEvent
from app.brain.prompts import system_prompt
from app.brain.speech import SpeechStream, number_words, time_words, to_speech
from app.brain.store import Store
from app.brain.tools import Tools, _suggest
from tests.test_brain import FakeModel, next_open_day, sse_text
from tests.test_calls import make, say, visible


def test_prompt_lists_hindi_speciality_and_digits_rule():
    p = system_prompt("today")
    assert "जनरल फिजिशियन" in p and "बच्चों की डॉक्टर" in p
    assert "Whenever you mention a doctor, say their speciality too" in p
    assert "Write EVERY number as digits" in p


@pytest.mark.parametrize("text, spoken", [
    ("10:00", "सुबह दस बजे"), ("10:15", "सुबह सवा दस बजे"), ("10:30", "सुबह साढ़े दस बजे"),
    ("10:45", "सुबह पौने ग्यारह बजे"), ("12:30", "दोपहर साढ़े बारह बजे"), ("13:30", "दोपहर डेढ़ बजे"),
    ("17:00", "शाम पाँच बजे"), ("19:50", "शाम सात बजकर पचास मिनट"), ("5 PM", "शाम पाँच बजे"),
    ("10:00–13:00", "सुबह दस बजे से दोपहर एक बजे तक"),
    ("98765 43210", "नौ आठ सात छह पाँच, चार तीन दो एक शून्य"),
    ("21 November", "इक्कीस नवंबर"), ("21 November 2026", "इक्कीस नवंबर दो हज़ार छब्बीस"),
    ("₹500", "पाँच सौ रुपये"), ("108", "एक सौ आठ"), ("9 अंक", "नौ अंक"),
])
def test_speech(text, spoken):
    assert to_speech(text) == spoken


def test_number_words():
    assert number_words(2026) == "दो हज़ार छब्बीस" and number_words(1500) == "एक हज़ार पाँच सौ"


def test_stream_never_splits_a_number():
    st = SpeechStream()
    pieces = ["आपका नंबर 987", "65 4", "3210 है। समय 10", ":", "15 है, ठीक", "? 21 Nove", "mber को।"]
    out = "".join(st.feed(p) for p in pieces) + st.flush()
    assert out == ("आपका नंबर नौ आठ सात छह पाँच, चार तीन दो एक शून्य है। समय सुबह सवा दस बजे है, ठीक? "
                   "इक्कीस नवंबर को।")


def test_voice_gets_words_screen_gets_digits(tmp_path):
    client, calls = make(FakeModel([[StreamEvent(text="कल 10:15 या 17:00 खाली है।")]]), tmp_path)
    calls.start("call-1")
    assert sse_text(say(client, "kal")) == "कल सुबह सवा दस बजे या शाम पाँच बजे खाली है।"
    agent = [e for e in visible(calls) if e["kind"] == "agent"][-1]["data"]
    assert agent["text"] == "कल 10:15 या 17:00 खाली है।"
    assert "10:15 AM" in agent["display"] and "5:00 PM" in agent["display"]


def test_availability_suggests_three_and_summarises(tmp_path):
    r = json.loads(Tools(Store(str(tmp_path / "a.db"))).run(
        "check_availability", json.dumps({"doctor_id": "dr-sharma", "date": next_open_day().isoformat()})))
    assert r["suggest"] == ["10:00", "10:15", "17:00"]
    assert "evening 17:00–19:45" in r["summary"] and "free_times" not in r


def test_preferences():
    t = ["10:00", "10:15", "11:00", "12:00", "12:30", "17:00", "17:15", "17:30", "19:45"]
    assert _suggest(t, "evening") == ["17:00", "17:15", "17:30"]
    assert _suggest(t, "11:20") == ["10:15", "11:00", "12:00"]
    assert _suggest(t, "morning") == ["10:00", "10:15", "11:00"]


def test_short_rate_limit_is_retried_once(monkeypatch):
    import asyncio
    import httpx
    from openai import RateLimitError
    from app.brain import llm

    m = llm.OpenAICompatibleModel("http://x", "k", "m")
    calls = {"n": 0}

    async def fake_create(messages, tools):
        calls["n"] += 1
        if calls["n"] == 1:
            resp = httpx.Response(429, request=httpx.Request("POST", "http://x"))
            raise RateLimitError("Rate limit reached. Please try again in 0.1s.", response=resp, body=None)
        async def empty():
            if False:
                yield
        return empty()
    monkeypatch.setattr(m, "_create", fake_create)

    async def run():
        return [ev async for ev in m.stream([], [])]
    events = asyncio.run(run())
    assert calls["n"] == 2 and events[0].retried_after == 0.1


def test_time_range_on_screen_and_in_speech():
    from app.brain.router import _for_screen
    text = "हम 10:00–13:00 और 17:00–20:00 तक खुलते हैं।"
    assert "10:00 AM–1:00 PM aur 5:00 PM–8:00 PM" in _for_screen(text)          # not "10001300"
    assert to_speech(text).count("तक") == 2                                      # not "तक तक"
