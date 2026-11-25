"""Booking needs every detail from the caller, and a read-back they answered.
The model invented "राहुल शर्मा" / "98765 43210" and tried to book before asking
(call-8233826a3a2a, 21 Nov), and booked with 9876543210 after just a name
(call-21fb716bf95f, 20 Nov). These checks are in code, not just in the prompt."""
import json

from app.brain.store import Store
from app.brain.tools import Tools, name_was_said
from tests.test_brain import next_open_day

DAY = next_open_day().isoformat()


def book(tmp_path, conversation, name="Ankit Pandey", phone="12345 12345", time="17:15", store=None):
    args = {"doctor_id": "dr-sharma", "date": DAY, "time": time, "patient_name": name, "patient_phone": phone}
    caller = "\n".join(m["content"] for m in conversation if m["role"] == "user")
    tools = Tools(store or Store(str(tmp_path / "m.db")))
    return json.loads(tools.run("book_appointment", json.dumps(args), caller_text=caller, conversation=conversation))


U = lambda t: {"role": "user", "content": t}
A = lambda t: {"role": "assistant", "content": t}
READBACK = A(f"Ankit Pandey, Dr. Anil Sharma, {DAY}, 17:15, फ़ोन 12345 12345। क्या सब सही है, या कुछ बदलना है?")


def test_invented_name_and_phone_refused(tmp_path):
    # Exactly the 21 Nov call: the caller had only chosen a time.
    r = book(tmp_path, [U("इक्कीस November."), A("17:00, 17:15 या 17:30?"), U("सवा पांच बजे")],
             name="राहुल शर्मा", phone="98765 43210")
    assert r["booked"] is False and "ask the patient's name" in r["error"]


def test_invented_phone_refused_after_name(tmp_path):
    r = book(tmp_path, [U("अंकित पांडे"), A("फ़ोन नंबर?")], phone="98765 43210")
    assert "ask the caller for their phone number" in r["error"]


def test_no_readback_refused(tmp_path):
    r = book(tmp_path, [U("अंकित पांडे"), A("फ़ोन नंबर बताइए।"), U("वन टू three four five One two three four five")])
    assert "read back name, doctor, date, time and phone" in r["error"]


def test_readback_in_same_turn_is_not_enough(tmp_path):
    # The caller must answer the read-back: booking right after it is refused.
    r = book(tmp_path, [U("अंकित पांडे"), U("One two three four five one two three four five"), READBACK])
    assert "wait for the caller's answer" in r["error"]


def test_caller_wants_a_change(tmp_path):
    r = book(tmp_path, [U("अंकित पांडे"), U("12345 12345"), READBACK, U("नहीं, समय बदलना है")])
    assert "ask what to change" in r["error"]


def test_all_details_then_booked(tmp_path):
    r = book(tmp_path, [U("अंकित पांडे"), U("One two three four five one two three four five"), READBACK,
                        U("हाँ जी, सही है")])
    assert r["booked"] is True


def test_names_match_across_scripts():
    assert name_was_said("Rohit", "जी रोहित")
    assert name_was_said("Mohit Singla", "मोहित शंगला")
    assert not name_was_said("राहुल शर्मा", "सवा पांच बजे, इक्कीस November")


def test_same_phone_different_person_is_a_new_booking(tmp_path):
    # 21 Nov Sarvam call: Mohit's 10:30 was treated as Rohit's 10:00 booking.
    store = Store(str(tmp_path / "d.db"))
    conv = lambda name, t: [U(name), U("12345 12345"),
                            A(f"{name}, {DAY}, {t}, फ़ोन 12345 12345। सही है?"), U("हाँ")]
    assert book(tmp_path, conv("रोहित", "10:00"), name="Rohit", time="10:00", store=store)["booked"]
    r = book(tmp_path, conv("मोहित शंगला", "10:30"), name="Mohit Shangla", time="10:30", store=store)
    assert r["booked"] is True
    again = book(tmp_path, conv("मोहित शंगला", "10:30"), name="Mohit Shangla", time="11:00", store=store)
    assert again.get("already_booked") is True             # same person again: not booked twice


def test_each_doctor_has_own_schedule(tmp_path, monkeypatch):
    # The clinic has 2 doctors with the same hours; a doctor can have their own.
    from datetime import date, time
    from app.brain import clinic
    from app.brain.store import Store
    monkeypatch.setitem(clinic.DOCTORS, "dr-test", {
        "name": "Dr. Test", "speciality": "Dentist", "speciality_hi": "दाँतों के डॉक्टर", "fee_inr": 400,
        "days": {0, 2, 4}, "sessions": [(time(17, 0), time(20, 0))]})
    s = Store(str(tmp_path / "s.db"))
    tue, wed = date(2026, 12, 1), date(2026, 12, 2)
    assert s.all_slots(tue, "dr-test") == []                                   # Mon, Wed, Fri only
    assert {t.hour for t in s.all_slots(wed, "dr-test")} == {17, 18, 19}       # evenings only
    r = json.loads(Tools(s).run("check_availability", json.dumps({"doctor_id": "dr-test", "date": "2026-12-01"})))
    assert r["note"] == "Dr. Test does not work on Tuesday" and r["works"] == "Mon, Wed, Fri 17:00–20:00"


def test_prompt_has_two_doctors_and_female_receptionist():
    from datetime import datetime
    from app.brain.prompts import system_prompt
    from app.brain.store import TZ
    p = system_prompt("today", datetime(2026, 11, 21, 15, 0, tzinfo=TZ))
    assert "Anil Sharma" in p and "Priya Mehta" in p and "Rakesh Gupta" not in p
    assert "a woman" in p and "Never invent, guess or fill in a name" in p


def test_prompt_denies_unavailable_doctor_after_one_offer():
    # call-0598cf93cae3: asked twice for a bones doctor, got the general physician pushed twice,
    # then "ठीक है" started a booking with him.
    from app.brain.prompts import system_prompt
    p = system_prompt("today")
    assert "you may mention the general physician once" in p
    assert "don't offer the general physician again" in p
    assert "उपलब्ध नहीं हैं" in p
    assert 'a bare "ठीक है" / "ok" after refusing is not a request to book' in p
