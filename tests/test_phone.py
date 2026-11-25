"""Phone numbers: the booking tool must refuse numbers the caller never said."""
import json
from datetime import date, timedelta

from app.brain.phone import normalise, spoken_digits, was_said
from app.brain.store import Store
from app.brain.tools import Tools


def test_spoken_digits_from_the_real_call():
    # Exactly what STT produced on 20 Nov: glued words, 12 digits.
    assert spoken_digits("three four four four nine six eight twoone two three four five.") == "344496821 2345".replace(" ", "")
    assert spoken_digits("Threefour four nine sixeight seven five four three two one.") == "344968754321"


def test_spoken_digits_formats():
    assert spoken_digits("नौ आठ सात छह पांच चार तीन दो एक शून्य") == "9876543210"
    assert spoken_digits("nau aath saat double five 43210") == "9875543210"
    assert spoken_digits("९८७६५ ४३२१०") == "9876543210"
    assert spoken_digits("mera phone number hai") == ""          # "phone" is not split into "one"


def test_normalise():
    assert normalise("+91 98765-43210") == "9876543210"
    assert normalise("098765 43210") == "9876543210"


def test_was_said():
    assert was_said("9876543210", "mera number hai nine eight seven six five four three two one zero")
    assert not was_said("9876543210", "three four four four nine six eight two one")


def _book(tmp_path, phone, heard):
    d = date.today() + timedelta(days=1)
    while d.weekday() == 6:
        d += timedelta(days=1)
    args = {"doctor_id": "dr-sharma", "date": d.isoformat(), "time": "10:00",
            "patient_name": "Rohit", "patient_phone": phone}
    return json.loads(Tools(Store(str(tmp_path / "p.db"))).run("book_appointment", json.dumps(args),
                                                               caller_text="मेरा नाम रोहित है। " + heard))


def test_booking_refuses_made_up_number(tmp_path):
    # The 20 Nov bug: caller said a garbled number, LLM booked 9876543210.
    r = _book(tmp_path, "9876543210", "three four four four nine six eight twoone two three four five.")
    assert "error" in r and "not said" in r["error"]


def test_booking_refuses_wrong_length(tmp_path):
    r = _book(tmp_path, "65432112278", "six five four three two one one two two seven eight")
    assert "error" in r and "10 digits" in r["error"]


def test_booking_accepts_number_caller_said(tmp_path):
    r = _book(tmp_path, "98765 43210", "haan, number hai nau aath saat chhe paanch, chaar teen do ek shunya")
    assert r["booked"] is True
