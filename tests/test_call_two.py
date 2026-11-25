"""Fixes from the second test call (20 Nov, call-06b84a9069b8):
re-booking on "thank you", memory of tool results, digits, reply trimming."""
import json

from app.brain.llm import StreamEvent, ToolCall
from app.brain.memory import call_memory
from app.brain.phone import annotate_digits, digits_for_display
from app.brain.router import _cut_after_sentences
from tests.test_brain import FakeModel, next_open_day, sse_text
from tests.test_calls import make, say, visible

PHONE_WORDS = "एक दो तीन, एक दो तीन,एक दो तीन,चार."     # exactly what STT wrote in that call


def book_call(day, time="11:30"):
    return ToolCall("b1", "book_appointment", json.dumps({
        "doctor_id": "dr-sharma", "date": day, "time": time,
        "patient_name": "Rohit Bidoli", "patient_phone": "1231231234"}))


def test_thank_you_does_not_book_twice(tmp_path):
    day = next_open_day().isoformat()
    model = FakeModel([
        [StreamEvent(tool_calls=[book_call(day)])], [StreamEvent(text="बुक हो गया है।")],
        # On "धन्यवाद" the model (wrongly) tries again, even with another time:
        [StreamEvent(tool_calls=[book_call(day, "10:30")])], [StreamEvent(text="आपकी बुकिंग पक्की है।")],
    ])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    history = [{"role": "user", "content": "रोहित बिदोली"}, {"role": "user", "content": PHONE_WORDS},
               {"role": "assistant", "content": f"Rohit Bidoli, Dr. Anil Sharma, {day}, 11:30, "
                                                "फ़ोन 12312 31234। क्या सब सही है?"}]
    def turn(text):
        history.append({"role": "user", "content": text})
        r = client.post("/llm/chat/completions?call=call-1", headers={"Authorization": "Bearer k"},
                        json={"stream": True, "messages": history})
        history.append({"role": "assistant", "content": sse_text(r)})
    turn("हां जी")
    turn("धन्यवाद")
    tools = [e["data"]["result"] for e in visible(calls) if e["kind"] == "tool"]
    assert tools[0]["booked"] is True
    assert tools[1]["already_booked"] is True and tools[1]["booking_id"] == tools[0]["booking_id"]
    # The second turn's system prompt carried the memory of booking #1:
    system = model.seen[2][0]["content"]
    assert f"Booked #{tools[0]['booking_id']}" in system and "do NOT call book_appointment again" in system


def test_llm_gets_exact_digits(tmp_path):
    model = FakeModel([[StreamEvent(text="ठीक है।")]])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    say(client, "Nine eightseven six five four three two one")
    assert model.seen[0][-1]["content"].endswith("[digits heard: 987654321, 9 digits]")
    caller = [e for e in visible(calls) if e["kind"] == "caller"][0]["data"]
    assert caller["display"] == "987654321" and caller["text"].startswith("Nine")


def test_display_and_annotation():
    assert digits_for_display(PHONE_WORDS) == "12312 31234."
    assert digits_for_display("Dr. Sharma se do baje") == "Dr. Sharma se do baje"
    assert annotate_digits("kal do baje") == "kal do baje"          # short numbers: no note


def test_memory_note():
    events = [
        {"kind": "tool", "data": {"name": "check_availability", "args": {},
                                  "result": {"doctor": "Dr. Anil Sharma", "date": "2026-11-24",
                                             "free_times": ["10:00", "10:15"], "note": None}}},
        {"kind": "tool", "data": {"name": "book_appointment",
                                  "args": {"patient_name": "Rohit", "patient_phone": "1231231234"},
                                  "result": {"booked": True, "booking_id": 4, "doctor": "Dr. Anil Sharma",
                                             "when": "Tuesday 24 November 2026, 11:30", "fee_inr": 500}}},
        {"kind": "caller", "data": {"text": "ignored"}},
    ]
    note = call_memory(events)
    assert "Booked #4: Dr. Anil Sharma, Tuesday 24 November 2026, 11:30" in note
    assert "10:00, 10:15" in note
    assert call_memory([]) == ""


def test_cap_only_on_real_overrun(tmp_path):
    three = "पहला। दूसरा? तीसरा।"
    client, calls = make(FakeModel([[StreamEvent(text=three)]]), tmp_path)
    calls.start("call-1")
    assert sse_text(say(client, "hello")) == three
    agent = [e for e in visible(calls) if e["kind"] == "agent"][-1]["data"]
    assert agent["capped"] is False           # ended at sentence 3: not a cut
    assert _cut_after_sentences(three + " चौथा।", 3) == len(three)


def test_question_then_tool_speaks_once(tmp_path):
    day = next_open_day().isoformat()
    model = FakeModel([
        [StreamEvent(text="किस दिन आना चाहेंगे?"),
         StreamEvent(tool_calls=[ToolCall("c1", "check_availability",
                                          json.dumps({"doctor_id": "dr-sharma", "date": day}))])],
        [StreamEvent(text="कृपया दिन बताइए?")],       # must never be spoken
    ])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    assert sse_text(say(client, "Dr Sharma")) == "किस दिन आना चाहेंगे?"
    assert len(model.seen) == 1
