"""Hindi times and dates in words -> digits, for the console only.

The agent *speaks* times and dates in words (the prompt asks for that, so the
voice sounds natural). On screen, digits are easier to read:

    "दस बजकर पंद्रह मिनट"   -> "10:15 AM"
    "साढ़े दस" / "सवा ग्यारह" -> "10:30 AM" / "11:15 AM"
    "शाम पाँच बजे"          -> "5:00 PM"
    "इक्कीस नवंबर"          -> "21 नवंबर"   (Hinglish then shows "21 November")
    "दो हज़ार छब्बीस"        -> "2026"

AM/PM: "सुबह" means AM; "दोपहर", "शाम", "रात" mean PM. Without one, 7-11 is
AM and 12-6 is PM, which fits clinic hours.
"""
from __future__ import annotations

import re

_NUMBERS = {
    1: "एक", 2: "दो", 3: "तीन", 4: "चार", 5: "पाँच पांच", 6: "छह छः छै", 7: "सात", 8: "आठ",
    9: "नौ", 10: "दस", 11: "ग्यारह", 12: "बारह", 13: "तेरह", 14: "चौदह", 15: "पंद्रह पन्द्रह",
    16: "सोलह", 17: "सत्रह", 18: "अठारह", 19: "उन्नीस", 20: "बीस", 21: "इक्कीस", 22: "बाईस",
    23: "तेईस", 24: "चौबीस", 25: "पच्चीस", 26: "छब्बीस", 27: "सत्ताईस", 28: "अट्ठाईस अठ्ठाईस",
    29: "उनतीस", 30: "तीस", 31: "इकतीस", 32: "बत्तीस", 33: "तैंतीस", 34: "चौंतीस", 35: "पैंतीस",
    36: "छत्तीस", 37: "सैंतीस", 38: "अड़तीस", 39: "उनतालीस", 40: "चालीस", 41: "इकतालीस",
    42: "बयालीस", 43: "तैंतालीस", 44: "चवालीस", 45: "पैंतालीस", 46: "छियालीस", 47: "सैंतालीस",
    48: "अड़तालीस", 49: "उनचास", 50: "पचास", 51: "इक्यावन", 52: "बावन", 53: "तिरेपन",
    54: "चौवन", 55: "पचपन", 56: "छप्पन", 57: "सत्तावन", 58: "अट्ठावन", 59: "उनसठ",
}
WORD_TO_NUM = {w: n for n, ws in _NUMBERS.items() for w in ws.split()}
_NUM = "|".join(sorted(map(re.escape, WORD_TO_NUM), key=len, reverse=True))
_MONTHS = ("जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|सितम्बर|"
           "अक्टूबर|अक्तूबर|नवंबर|नवम्बर|दिसंबर|दिसम्बर")
# Word boundaries for Devanagari (the danda । counts as punctuation, not a letter).
_B = "(?<![\u0900-\u0963\u0966-\u097F])"
_E = "(?![\u0900-\u0963\u0966-\u097F])"
_PART = r"(?:(?P<part>सुबह|दोपहर|शाम|रात)\s+)?"

_TIME = re.compile(
    _B + _PART + r"(?:"
    rf"(?P<h1>{_NUM})\s+बजकर\s+(?P<m1>{_NUM})(?:\s+(?:मिनट|minute|minutes|min))?"   # दस बजकर पंद्रह (मिनट)
    rf"|(?P<frac>साढ़े|सवा|पौने)\s+(?P<h2>{_NUM})(?:\s+बजे)?"                        # साढ़े दस (बजे)
    rf"|(?P<half>डेढ़|ढाई)(?:\s+बजे)?"                                                 # डेढ़ / ढाई बजे
    rf"|(?P<h3>{_NUM})\s+बजे"                                                         # दस बजे
    r")" + _E
)
_DATE = re.compile(_B + rf"(?P<d>{_NUM})(?=\s+(?:तारीख|{_MONTHS}){_E})")
_YEAR = re.compile(_B + rf"दो\s+हज़ार\s+(?P<y>{_NUM})" + _E)


def _fmt(hour: int, minute: int, part: str | None) -> str:
    if part == "सुबह":
        pm = False
    elif part in ("दोपहर", "शाम", "रात"):
        pm = True
    else:
        pm = hour == 12 or hour <= 6                     # clinic hours: 10-1 and 5-8
    h12 = hour % 12 or 12
    return f"{h12}:{minute:02d} {'PM' if pm else 'AM'}"


def _time(m: re.Match) -> str:
    part = m.group("part")
    if m.group("h1"):
        return _fmt(WORD_TO_NUM[m.group("h1")], WORD_TO_NUM[m.group("m1")], part)
    if m.group("frac"):
        h = WORD_TO_NUM[m.group("h2")]
        frac = m.group("frac")
        if frac == "साढ़े":
            return _fmt(h, 30, part)
        if frac == "सवा":
            return _fmt(h, 15, part)
        return _fmt(h - 1 or 12, 45, part)               # पौने दस = 9:45
    if m.group("half"):
        return _fmt(1 if m.group("half") == "डेढ़" else 2, 30, part)
    return _fmt(WORD_TO_NUM[m.group("h3")], 0, part)


def times_and_dates_for_display(text: str) -> str:
    text = _YEAR.sub(lambda m: str(2000 + WORD_TO_NUM[m.group("y")]), text)
    text = _TIME.sub(_time, text)
    return _DATE.sub(lambda m: str(WORD_TO_NUM[m.group("d")]), text)
