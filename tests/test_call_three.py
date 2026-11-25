"""Fixes from the third test call (20 Nov, call-392d8abb2ddd): numbers STT wrote
in mixed scripts, Hindi times and dates on screen, and the read-back wording."""
import pytest

from app.brain.phone import annotate_digits, spoken_digits, was_said
from app.brain.prompts import system_prompt
from app.brain.router import _for_screen
from app.brain.spoken_times import times_and_dates_for_display


@pytest.mark.parametrize("stt, digits", [
    # Exactly what STT wrote in that call: English words in Devanagari, glued mixed scripts.
    ("वन टू three four five six seven eight.Ninesix.", "1234567896"),
    ("Nine eight seven six five four three two वन nine", "9876543219"),
    ("One,टू, threefourfivesixseveneightninethree.", "1234567893"),
    ("सेवन six five four three टू वनeight seven.", "765432187"),
])
def test_mixed_script_numbers(stt, digits):
    assert spoken_digits(stt) == digits


def test_the_wrongly_refused_number_is_accepted_now():
    assert was_said("1234567893", "One,टू, threefourfivesixseveneightninethree.")


def test_llm_note_counts_digits_not_words():
    assert annotate_digits("threefourfivesixseveneightninethree").endswith("[digits heard: 34567893, 8 digits]")


@pytest.mark.parametrize("deva, shown", [
    ("दस बजकर पंद्रह मिनट", "10:15 AM"), ("दस बजकर तीस मिनट।", "10:30 AM।"), ("दस बजे", "10:00 AM"),
    ("साढ़े दस", "10:30 AM"), ("सवा ग्यारह बजे", "11:15 AM"), ("पौने एक", "12:45 PM"),
    ("शाम पाँच बजे", "5:00 PM"), ("सुबह सात बजे", "7:00 AM"), ("एक बजे", "1:00 PM"),
    ("इक्कीस नवंबर दो हज़ार छब्बीस", "21 नवंबर 2026"), ("बाईस तारीख को", "22 तारीख को"),
])
def test_times_and_dates(deva, shown):
    assert times_and_dates_for_display(deva) == shown


def test_offered_times_screen_text():
    said = "इक्कीस तारीख को उपलब्ध समय हैं—दस बजे, दस बजकर पंद्रह मिनट, या दस बजकर तीस मिनट। कौन सा समय?"
    assert "10:00 AM, 10:15 AM, ya 10:30 AM" in _for_screen(said)
    assert _for_screen(said).startswith("21 tareekh")


def test_digits_already_written_stay_as_they_are():
    assert _for_screen("कृपया 108 पर कॉल कीजिए, 10:30 बजे") .startswith("Kripya 108 par call kijiye, 10:30")


def test_prompt_asks_for_changes_not_only_yes():
    p = system_prompt("today")
    assert "क्या सब सही है, या कुछ बदलना है?" in p
    assert 'Never tell the caller to say only "yes"' in p
