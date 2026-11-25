"""Fixes from the Deepgram language=multi test call (20 Nov, call-37a2b60c5c40):
Hindi heard as Turkish/Persian/Kannada, invented example dates (a Sunday),
and "बाईस (22)" spoken twice."""
from datetime import datetime

import pytest

from app.brain.prompts import UNCLEAR_REPLY, next_open_days, system_prompt
from app.brain.speech import to_speech
from app.brain.store import TZ
from app.brain.transcript import is_unclear, strip_foreign
from tests.test_brain import FakeModel, sse_text
from tests.test_calls import kinds, make, say


@pytest.mark.parametrize("heard", ["Doktor annem dışarı mı?", "İki sınavım var.", "ده حسابم ابر."])
def test_wrong_language_is_unclear(heard):
    assert is_unclear(heard)


@pytest.mark.parametrize("heard", ["मुझे doctor को दिखाना है.", "D R Anil Sharma.", "वन टू three four five",
                                   "बाइस November को मैं लेना चाहूंगा.ಅಪಾಯಿಂಟ್ ಮೆಂಟ್."])
def test_hindi_and_english_are_clear(heard):
    assert not is_unclear(heard)


def test_a_few_foreign_words_are_dropped():
    assert strip_foreign("बाइस November को मैं लेना चाहूंगा.ಅಪಾಯಿಂಟ್ ಮೆಂಟ್.") == "बाइस November को मैं लेना"


def test_unclear_turn_asks_to_repeat_without_llm(tmp_path):
    model = FakeModel([])
    client, calls = make(model, tmp_path)
    calls.start("call-1")
    assert sse_text(say(client, "İki sınavım var.")) == UNCLEAR_REPLY
    assert model.seen == [] and "unclear" in kinds(calls)


def test_emergency_still_wins_over_unclear(tmp_path):
    client, calls = make(FakeModel([]), tmp_path)
    calls.start("call-1")
    assert "108" in sse_text(say(client, "seene mein dard ہے ہے ہے"))


def test_next_open_days_skip_sunday_and_closed_today():
    days = next_open_days(datetime(2026, 11, 20, 23, 45, tzinfo=TZ), 5)  # Friday night, after closing
    assert [d.day for d in days] == [21, 23, 24, 25, 26]                 # Sat, then Mon...: no Sunday 22
    assert next_open_days(datetime(2026, 11, 20, 9, 0, tzinfo=TZ))[0].day == 20   # Friday morning: today


def test_prompt_lists_open_days():
    p = system_prompt("today", datetime(2026, 11, 20, 23, 45, tzinfo=TZ))
    assert "works Mon–Sat 10:00–13:00 and 17:00–20:00; next days: Sat 21 November, Mon 23 November" in p
    assert "say you didn't catch it" in p


def test_number_not_spoken_twice():
    assert to_speech("जैसे बाईस (22) के बाद") == "जैसे बाईस के बाद"
    assert to_speech("22 (बाईस) नवंबर") == "बाईस नवंबर"
