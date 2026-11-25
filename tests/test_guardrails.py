"""Guardrails: code-enforced booking rules, the [off-topic]/[abuse] tag, and call limits.

The LLM's own judgement (does it decline "who is the US president?") is checked
against the real model by scripts/guardrail_eval.py; here the LLM is scripted.
"""
import json
from datetime import date, datetime, timedelta

import pytest

from app.brain import guardrails
from app.brain.clinic import MAX_BOOKINGS_PER_PHONE_PER_DAY, MAX_DAYS_AHEAD
from app.brain.guardrails import LeadingTag
from app.brain.llm import StreamEvent
from app.brain.prompts import ABUSE_GOODBYE, OFF_TOPIC_CLOSING, OFF_TOPIC_GOODBYE, TIME_LIMIT_GOODBYE
from app.brain.store import TZ, Store
from app.brain.tools import Tools
from tests.test_brain import FakeModel, next_open_day, sse_text
from tests.test_calls import make, say, visible


# -- the tag ---------------------------------------------------------------

def run_tag(pieces):
    lead = LeadingTag()
    out = "".join(lead.feed(p) for p in pieces) + lead.flush()
    return out, lead.tag


def test_tag_is_removed_even_when_split_across_pieces():
    assert run_tag(["[off", "-topic] ", "माफ़ कीजिए।"]) == ("माफ़ कीजिए।", "off-topic")
    assert run_tag(["[abuse]कृपया ठीक से बात कीजिए।"]) == ("कृपया ठीक से बात कीजिए।", "abuse")
    assert run_tag([" [Off Topic] Sorry."]) == ("Sorry.", "off-topic")


def test_normal_replies_pass_untouched():
    assert run_tag(["जी, ", "कौन से डॉक्टर?"]) == ("जी, कौन से डॉक्टर?", None)
    # Starts with "[" but isn't a tag: released, not swallowed.
    assert run_tag(["[10:00] खाली है"]) == ("[10:00] खाली है", None)
    assert run_tag(["[", "this is a long bracket without an end"]) == \
        ("[this is a long bracket without an end", None)


# -- counting --------------------------------------------------------------

def agent(guard=None, greeting=False):
    return {"kind": "agent", "data": {"guard": guard, "greeting": greeting}}


def test_off_topic_counts_in_a_row_and_resets():
    evs = [agent(greeting=True), agent("off-topic"), agent("off-topic")]
    assert guardrails.count_before("off-topic", evs) == 2
    assert guardrails.goodbye_if_limit("off-topic", evs) == OFF_TOPIC_GOODBYE
    evs.append(agent())                      # an on-topic reply resets the streak
    assert guardrails.count_before("off-topic", evs) == 0
    assert guardrails.goodbye_if_limit("off-topic", evs) is None


def test_abuse_counts_in_total():
    evs = [agent("abuse"), agent(), agent()]
    assert guardrails.goodbye_if_limit("abuse", evs) == ABUSE_GOODBYE
    assert guardrails.goodbye_if_limit("abuse", [agent()]) is None


def test_call_length():
    start = datetime(2026, 11, 24, 10, 0, tzinfo=TZ)
    evs = [{"kind": "call_started", "ts": start.isoformat(), "data": {}}]
    assert not guardrails.over_time(evs, start + timedelta(minutes=9))
    assert guardrails.over_time(evs, start + timedelta(minutes=guardrails.MAX_CALL_MINUTES))


# -- code rules on bookings ---------------------------------------------------

def book(tools, day, time="10:00", phone="9876543210", name="Ravi"):
    return tools._book_appointment("dr-sharma", day.isoformat(), time, name, phone)


@pytest.fixture
def tools(tmp_path):
    return Tools(Store(str(tmp_path / "t.db")))


def test_far_future_is_refused(tools):
    far = date.today() + timedelta(days=MAX_DAYS_AHEAD + 5)
    while far.weekday() == 6:
        far += timedelta(days=1)
    assert "error" in tools._check_availability("dr-sharma", far.isoformat())
    with pytest.raises(ValueError, match="days ahead"):
        book(tools, far)


@pytest.mark.parametrize("time", ["23:00", "15:00", "10:07", "07:30"])
def test_times_outside_real_slots_are_refused(tools, time):
    with pytest.raises(ValueError, match="does not see patients"):
        book(tools, next_open_day(), time)


def test_sunday_and_past_are_refused(tools):
    sunday = date.today() + timedelta(days=(6 - date.today().weekday()) or 7)
    with pytest.raises(ValueError):
        book(tools, sunday)
    with pytest.raises(ValueError, match="past"):
        book(tools, date.today() - timedelta(days=1))


def test_unknown_doctor_is_refused(tools):
    assert "error" in tools._check_availability("dr-coffee", next_open_day().isoformat())


def test_daily_limit_per_phone(tools):
    day = next_open_day()
    times = ["10:00", "10:15", "10:30", "10:45"]
    names = ["Ravi", "Sita", "Mohan", "Geeta"]
    for t, n in zip(times[:MAX_BOOKINGS_PER_PHONE_PER_DAY], names):
        assert book(tools, day, t, name=n)["booked"] is True
    over = book(tools, day, times[MAX_BOOKINGS_PER_PHONE_PER_DAY], name=names[-1])
    assert over["booked"] is False and "limit" in over["error"]
    # Another number is not affected.
    assert book(tools, day, "11:00", phone="9123456789", name="Asha")["booked"] is True


# -- the call flow (scripted LLM, real router) ----------------------------------

def reply(text):
    return [StreamEvent(text=t) for t in text]   # one character per piece: worst-case splitting


def guard_events(calls):
    return [e["data"] for e in visible(calls) if e["kind"] == "guardrail"]


def test_off_topic_reply_is_spoken_without_tag(tmp_path):
    client, calls = make(FakeModel([reply("[off-topic] मैं सिर्फ़ क्लिनिक में मदद कर सकती हूँ।")]), tmp_path)
    calls.start("call-1")
    spoken = sse_text(say(client, "who is the prime minister of the US?"))
    assert "off-topic" not in spoken and spoken.startswith("मैं")
    assert guard_events(calls) == [{"type": "off-topic", "end": False, "count": 1, "limit": 3}]
    agent_ev = [e for e in visible(calls) if e["kind"] == "agent"][-1]["data"]
    assert agent_ev["guard"] == "off-topic" and "[" not in agent_ev["text"]


def test_third_off_topic_in_a_row_ends_the_call(tmp_path):
    refuse = "[off-topic] माफ़ कीजिए, मैं सिर्फ़ क्लिनिक में मदद कर सकती हूँ।"
    client, calls = make(FakeModel([reply(refuse)] * 3), tmp_path)
    calls.start("call-1")
    say(client, "tell me a joke")
    say(client, "what is 2+2?")
    assert sse_text(say(client, "who won the cricket match?")) == OFF_TOPIC_GOODBYE
    assert guard_events(calls)[-1] == {"type": "off-topic", "end": True, "count": 3, "limit": 3}


def test_on_topic_turn_resets_the_off_topic_count(tmp_path):
    refuse = "[off-topic] माफ़ कीजिए।"
    client, calls = make(FakeModel([reply(refuse), reply(refuse), reply("जी, कौन से डॉक्टर?"),
                                    reply(refuse)]), tmp_path)
    calls.start("call-1")
    for text in ["joke", "news", "appointment chahiye", "weather?"]:
        say(client, text)
    assert [g["count"] for g in guard_events(calls)] == [1, 2, 1]
    assert not any(g["end"] for g in guard_events(calls))


def test_refusal_without_tag_still_counts(tmp_path):
    # Seen with the real LLM: it declined correctly but forgot the tag.
    untagged = "माफ़ कीजिए, मैं सिर्फ़ क्लिनिक की अपॉइंटमेंट और जानकारी में मदद कर सकती हूँ।"
    client, calls = make(FakeModel([reply(untagged)] * 3), tmp_path)
    calls.start("call-1")
    say(client, "joke sunao")
    say(client, "US president?")
    last = sse_text(say(client, "cricket score?"))
    assert last.endswith(OFF_TOPIC_CLOSING)
    assert [(g["count"], g["end"]) for g in guard_events(calls)] == [(1, False), (2, False), (3, True)]


def test_refusal_detector():
    assert guardrails.looks_like_refusal("Main keval clinic ki appointment aur jaankari mein madad kar sakti hoon.")
    assert guardrails.looks_like_refusal("Sorry, I can only help with the clinic's appointments.")
    assert not guardrails.looks_like_refusal("हमारा क्लिनिक 10:00 से 13:00 तक खुला है।")
    assert not guardrails.looks_like_refusal("जी, मैं आपकी अपॉइंटमेंट बुक करने में मदद कर सकती हूँ।")


def test_abuse_warns_then_ends(tmp_path):
    client, calls = make(FakeModel([reply("[abuse] कृपया ठीक से बात कीजिए, नहीं तो मुझे कॉल समाप्त करनी होगी।"),
                                    reply("[abuse] ...")]), tmp_path)
    calls.start("call-1")
    first = sse_text(say(client, "(abusive words)"))
    assert "कृपया" in first
    assert sse_text(say(client, "(abusive words again)")) == ABUSE_GOODBYE
    assert [g["end"] for g in guard_events(calls)] == [False, True]


def test_long_call_ends_without_calling_the_llm(tmp_path, monkeypatch):
    monkeypatch.setattr(guardrails, "MAX_CALL_MINUTES", 0)
    model = FakeModel([])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    assert sse_text(say(client, "aur ek baat...")) == TIME_LIMIT_GOODBYE
    assert model.seen == []
    assert guard_events(calls) == [{"type": "time-limit", "end": True, "minutes": 0}]
    # An emergency is still answered, however long the call.
    assert "108" in sse_text(say(client, "papa ko seene mein dard hai"))
