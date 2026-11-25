"""Fixes from the fifth test call (20 Nov, call-0a513e3fb6f8): doubled
"सुबह…बजे" in speech, a question asked twice around an availability check,
and the time step offering options after the caller already chose."""
import json

from fastapi.testclient import TestClient

from app.brain.llm import StreamEvent, ToolCall
from app.brain.prompts import system_prompt
from app.brain.speech import to_speech
from tests.test_brain import FakeModel, next_open_day, sse_text
from tests.test_calls import make, say


def test_no_doubled_part_of_day_or_baje():
    # Exactly what the LLM wrote in that call:
    assert to_speech("23 November को सुबह 10:00 बजे का अपॉइंटमेंट") == "तेईस नवंबर को सुबह दस बजे का अपॉइंटमेंट"
    assert to_speech("शाम 5:00 बजे") == "शाम पाँच बजे"        # 12-hour time read with its part of day


def availability_call():
    return ToolCall("c1", "check_availability",
                    json.dumps({"doctor_id": "dr-sharma", "date": next_open_day().isoformat()}))


def test_no_second_sentence_after_an_availability_check(tmp_path):
    model = FakeModel([
        [StreamEvent(text="कृपया अपना फ़ोन नंबर बताइए।"), StreamEvent(tool_calls=[availability_call()])],
        [StreamEvent(text="कृपया अपनी फ़ोन नंबर बताइए।")],      # the glued repeat: must not be spoken
    ])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    assert sse_text(say(client, "मोहित")) == "कृपया अपना फ़ोन नंबर बताइए।"
    assert len(model.seen) == 1


def test_booking_result_is_still_announced(tmp_path):
    day = next_open_day().isoformat()
    book = ToolCall("b1", "book_appointment", json.dumps({
        "doctor_id": "dr-sharma", "date": day, "time": "10:00",
        "patient_name": "Mohit", "patient_phone": "1234512345"}))
    model = FakeModel([
        [StreamEvent(text="एक क्षण।"), StreamEvent(tool_calls=[book])],
        [StreamEvent(text="आपका अपॉइंटमेंट बुक हो गया है।")],
    ])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    history = [{"role": "user", "content": "मोहित"},
               {"role": "user", "content": "वन टू three four fiveOne two three four five."},
               {"role": "assistant", "content": "Mohit, Dr. Anil Sharma, 10:00, फ़ोन 12345 12345। क्या सब सही है?"},
               {"role": "user", "content": "सब सही है"}]
    r = client.post("/llm/chat/completions?call=call-1", headers={"Authorization": "Bearer k"},
                    json={"stream": True, "messages": history})
    assert sse_text(r) == "एक क्षण।आपका अपॉइंटमेंट बुक हो गया है।"


def test_prompt_time_rules():
    p = system_prompt("today")
    assert "If the caller already named a time and it is in the result, accept it" in p
    assert "suggest at most 3 days, only from that doctor's \"next days\"" in p
    assert "never while asking for the name or phone number" in p


def test_booking_card_name_in_latin(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "m.db"))
    import importlib
    import app.config, app.main
    importlib.reload(app.config); main = importlib.reload(app.main)
    from datetime import datetime
    from app.brain.store import TZ
    slot = datetime.combine(next_open_day(), datetime.min.time(), TZ).replace(hour=10)
    main.store.book("dr-sharma", slot, "मोहित संगला", "1234512345")
    rows = TestClient(main.app).get("/api/bookings").json()
    assert rows[0]["patient_name_display"] == "Mohit Sangla"
