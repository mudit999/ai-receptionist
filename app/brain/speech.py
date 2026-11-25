"""Digits -> spoken Hindi, between the brain and the voice.

The LLM writes every number as digits (reliable; it made mistakes converting
times to Hindi itself, e.g. "दस बजे पंद्रह मिनट" and invented time ranges).
Our code then says them correctly, the same way every time:

    "10:15"         -> "सुबह सवा दस बजे"
    "17:00"         -> "शाम पाँच बजे"
    "10:00–13:00"   -> "सुबह दस बजे से दोपहर एक बजे तक"
    "98765 43210"   -> "नौ आठ सात छह पाँच, चार तीन दो एक शून्य"   (digit by digit)
    "21 November"   -> "इक्कीस नवंबर"
    "₹500"          -> "पाँच सौ रुपये"
    "108"           -> "एक सौ आठ"

The screen shows the LLM's text as written (digits), so it needs no guessing.
SpeechStream handles numbers split across streamed pieces ("10:" + "15").
"""
from __future__ import annotations

import re

_UNITS = ("शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह "
          "उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस "
          "तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस "
          "पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन "
          "अट्ठावन उनसठ साठ इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर "
          "बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी "
          "चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे "
          "छियानवे सत्तानवे अट्ठानवे निन्यानवे").split()
assert len(_UNITS) == 100
_DIGIT = _UNITS[:10]

MONTHS = {
    "january": "जनवरी", "february": "फ़रवरी", "march": "मार्च", "april": "अप्रैल", "may": "मई",
    "june": "जून", "july": "जुलाई", "august": "अगस्त", "september": "सितंबर", "october": "अक्टूबर",
    "november": "नवंबर", "december": "दिसंबर",
}
_MONTH_RE = "|".join(list(MONTHS) + [m[:3] for m in MONTHS] + list(MONTHS.values()))


def number_words(n: int) -> str:
    """0..99999 in Hindi words: 500 -> "पाँच सौ", 2026 -> "दो हज़ार छब्बीस"."""
    if n < 100:
        return _UNITS[n]
    parts = []
    if n >= 1000:
        parts.append(f"{number_words(n // 1000)} हज़ार")
        n %= 1000
    if n >= 100:
        parts.append(f"{_UNITS[n // 100]} सौ")
        n %= 100
    if n:
        parts.append(_UNITS[n])
    return " ".join(parts)


def digit_by_digit(digits: str) -> str:
    return " ".join(_DIGIT[int(d)] for d in digits)


def time_words(hour: int, minute: int, ampm: str | None = None) -> str:
    """24-hour (or 12-hour with AM/PM) time -> natural Hindi with part of day."""
    if ampm:
        hour = hour % 12 + (12 if ampm.lower() == "pm" else 0)
    part = ("सुबह" if hour < 12 else "दोपहर" if hour < 16 else "शाम" if hour < 20 else "रात")
    h12 = hour % 12 or 12
    nxt = h12 % 12 + 1
    if minute == 0:
        spoken = f"{_UNITS[h12]} बजे"
    elif minute == 30:
        spoken = "डेढ़ बजे" if h12 == 1 else "ढाई बजे" if h12 == 2 else f"साढ़े {_UNITS[h12]} बजे"
    elif minute == 15:
        spoken = f"सवा {_UNITS[h12]} बजे"
    elif minute == 45:
        spoken = f"पौने {_UNITS[nxt]} बजे"
    else:
        spoken = f"{_UNITS[h12]} बजकर {_UNITS[minute]} मिनट"
    return f"{part} {spoken}"


_TIME = r"(?P<{p}h>[01]?\d|2[0-3]):(?P<{p}m>[0-5]\d)(?:\s*(?P<{p}ap>[AaPp][Mm]))?"
_RANGE = re.compile(_TIME.format(p="a") + r"\s*(?:–|-|—|to|से)\s*" + _TIME.format(p="b")
                    + r"(?:\s*तक)?")   # absorb the LLM's own "तक"; we add it
# A time may come with the LLM's own "सुबह/शाम ..." before it and "बजे" after it
# ("सुबह 10:00 बजे"). We absorb both, so the voice never says "सुबह सुबह दस बजे बजे",
# and use the part of day to read 12-hour times ("शाम 5:00" is 17:00).
_PART_WORDS = "सुबह|दोपहर|शाम|रात"
_ONE_TIME = re.compile(rf"(?:(?P<part>{_PART_WORDS})\s+)?(?<![\d:])" + _TIME.format(p="")
                       + r"(?![\d:])(?:\s*बजे)?(?:\s+पर(?![\u0900-\u097F]))?")   # "10:00 पर" -> "दस बजे"
_HOUR_AMPM = re.compile(r"(?<![\d:])(?P<h>1[0-2]|0?[1-9])\s*(?P<ap>[AaPp]\.?[Mm]\.?)(?![A-Za-z])")
_PHONE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?(\d[\d\s-]{8,14}\d)(?!\d)")
_DATE = re.compile(rf"(?<!\d)(?P<d>[12]?\d|3[01])(?:st|nd|rd|th)?\s+(?P<m>{_MONTH_RE})\b(?:\s+(?P<y>\d{{4}}))?",
                   re.IGNORECASE)
_MONEY = re.compile(r"(?:₹|Rs\.?\s*|INR\s*)(?P<n>\d[\d,]*)(?:\s*(?:रुपये|रुपए|rupees))?", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\d:])\d+(?![\d:])")


def _phone(m: re.Match) -> str:
    digits = re.sub(r"\D", "", m.group(1))
    if len(digits) != 10:
        return m.group(0)                       # not a phone number; other rules handle it
    return f"{digit_by_digit(digits[:5])}, {digit_by_digit(digits[5:])}"


def _date(m: re.Match) -> str:
    key = m.group("m").lower()
    month = MONTHS.get(key) or next((v for k, v in MONTHS.items() if k[:3] == key), m.group("m"))
    out = f"{_UNITS[int(m.group('d'))]} {month}"
    if m.group("y"):
        out += f" {number_words(int(m.group('y')))}"
    return out


def _plain_number(m: re.Match) -> str:
    s = m.group()
    if len(s) > 5 or (len(s) > 1 and s.startswith("0")):
        return digit_by_digit(s)                # long codes / numbers with leading zero
    return number_words(int(s))


def _one_time(m: re.Match) -> str:
    hour, part = int(m["h"]), m["part"]
    if not m["ap"] and part and hour < 12:
        if part in ("शाम", "रात") or (part == "दोपहर" and hour <= 6):
            hour += 12                          # "शाम 5:00" -> 17:00
    return time_words(hour, int(m["m"]), m["ap"])


_WORD_NUM = {w: i for i, w in enumerate(_UNITS)}
_DUP_AFTER_WORD = re.compile(r"(?P<w>[\u0900-\u097F]+)\s*\(\s*(?P<d>\d+)\s*\)")
_DUP_AFTER_DIGITS = re.compile(r"(?P<d>\d+)\s*\(\s*(?P<w>[\u0900-\u097F]+)\s*\)")


def _drop_duplicate_numbers(text: str) -> str:
    """"बाईस (22)" / "22 (बाईस)" -> one number, so the voice doesn't say it twice."""
    same = lambda m: _WORD_NUM.get(m["w"]) == int(m["d"])
    text = _DUP_AFTER_WORD.sub(lambda m: m["w"] if same(m) else m[0], text)
    return _DUP_AFTER_DIGITS.sub(lambda m: m["d"] if same(m) else m[0], text)


def to_speech(text: str) -> str:
    """Replace digits with spoken Hindi. Order matters: specific patterns first."""
    text = _drop_duplicate_numbers(text)
    text = _RANGE.sub(lambda m: f"{time_words(int(m['ah']), int(m['am']), m['aap'])} से "
                                f"{time_words(int(m['bh']), int(m['bm']), m['bap'])} तक", text)
    text = _ONE_TIME.sub(_one_time, text)
    text = _HOUR_AMPM.sub(lambda m: time_words(int(m["h"]), 0, m["ap"].replace(".", "")), text)
    text = _PHONE.sub(_phone, text)
    text = _DATE.sub(_date, text)
    text = _MONEY.sub(lambda m: f"{number_words(int(m['n'].replace(',', '')))} रुपये", text)
    return _NUMBER.sub(_plain_number, text)


class SpeechStream:
    """Converts streamed LLM text piece by piece without splitting a number.

    Text is released up to the last clause break (। ? ! , ;) or, failing that,
    the last space that isn't next to a digit. Whatever might still be part of
    a number ("10:", "98765 4") waits for the next piece. flush() releases the rest."""

    _BREAK = re.compile(r"[।?!;](?:\s|$)|,\s")

    def __init__(self):
        self.buf = ""

    def feed(self, piece: str) -> str:
        self.buf += piece
        cut = 0
        for m in self._BREAK.finditer(self.buf):
            cut = m.end()
        if not cut:
            # A long clause without punctuation: release up to a space with no digit next to it.
            for m in re.finditer(r"(?<=[^\d\s:₹,-])\s+(?=[^\d\s₹+])", self.buf):
                cut = m.end()
        # Never cut inside a number that continues past the cut ("98765, 43210" uses ", ").
        while cut and re.search(r"\d[\s,:-]*$", self.buf[:cut]) and re.match(r"\s*\d", self.buf[cut:] or "x"):
            cut = self.buf.rfind(" ", 0, cut - 1) + 1
        if self.buf[cut:].strip() == "" and cut < len(self.buf):
            cut = len(self.buf)
        ready, self.buf = self.buf[:cut], self.buf[cut:]
        return to_speech(ready) if ready else ""

    def flush(self) -> str:
        ready, self.buf = self.buf, ""
        return to_speech(ready) if ready else ""
