"""Phone numbers: normalise them, and check the caller actually said them.

Why: in a test call the caller said a garbled number, and the LLM booked a
made-up one (9876543210) instead of asking again. The booking tool now
refuses any number whose digits don't appear in what the caller said.

STT writes spoken numbers in many ways, so we turn the caller's words into
a stream of digits first:
  "98765 43210"                   -> digits as written
  "nine eight seven..."           -> English words
  "नौ आठ सात..." / "nau aath saat" -> Hindi words, Devanagari or Latin
  "९८७६५"                          -> Devanagari digits
  "twoone", "sixeight"            -> words STT glued together
  "double five", "triple zero"    -> repeated digits
  "वन टू three"                     -> English words that STT (in Hindi mode)
                                       wrote in Devanagari letters
  "वनeight"                         -> mixed scripts glued together
"""
from __future__ import annotations

import re

_WORDS = {
    # English
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    # Hindi, Devanagari
    "शून्य": "0", "ज़ीरो": "0", "जीरो": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4",
    "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6", "छे": "6", "छै": "6", "सात": "7",
    "आठ": "8", "नौ": "9",
    # English number words written in Devanagari: STT runs in Hindi mode, so
    # "one two" often comes out as "वन टू" (seen in the 20 Nov test calls).
    "वन": "1", "टू": "2", "थ्री": "3", "फोर": "4", "फ़ोर": "4", "फाइव": "5", "फ़ाइव": "5",
    "सिक्स": "6", "सेवन": "7", "एट": "8", "ऐट": "8", "नाइन": "9",
    # Hindi, Latin script
    "shunya": "0", "ek": "1", "do": "2", "teen": "3", "char": "4", "chaar": "4",
    "paanch": "5", "panch": "5", "chhe": "6", "che": "6", "chah": "6", "saat": "7",
    "sat": "7", "aath": "8", "ath": "8", "nau": "9",
}
_REPEAT = {"double": 2, "डबल": 2, "triple": 3, "ट्रिपल": 3}
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# Longest first, so "chhe" wins over "che" when splitting glued words.
_WORD_RE = "|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True))
_GLUED = re.compile(rf"(?:{_WORD_RE})+")
_ONE_WORD = re.compile(_WORD_RE)


def normalise(phone: str) -> str:
    """Digits only, without +91 or a leading 0. '+91 98765-43210' -> '9876543210'."""
    digits = re.sub(r"\D", "", str(phone or "").translate(_DEVANAGARI_DIGITS))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


# A token is a run of Devanagari OR of other letters/digits, so mixed-script
# glue like "वनeight" splits into "वन" + "eight". Separators include the
# special hyphens LLMs write in read-backs ("एक‑दो‑तीन" uses U+2011).
_SEP = r"\s,.\-\u2010\u2011\u2013\u2014।?!:;()\"'"
_TOKEN = re.compile(rf"[\u0900-\u0963\u0966-\u097F]+|[^{_SEP}\u0900-\u097F]+")


def _token_digits(token: str, repeat: int) -> str | None:
    """Digits for one token, or None if it isn't a number."""
    if token.isdigit():
        return token * repeat if len(token) == 1 else token
    if _GLUED.fullmatch(token):
        # Only when the *whole* token is number words: "twoone" -> 2,1,
        # but "phone" or "doctor" are not split into "one" / "do".
        words = _ONE_WORD.findall(token)
        return _WORDS[words[0]] * repeat + "".join(_WORDS[w] for w in words[1:])
    return None


def digit_runs(text: str) -> list[tuple[int, int, str, int]]:
    """Runs of consecutive spoken numbers: (start, end, digits, number of tokens).

    Commas, dots and spaces don't break a run ("एक दो तीन, एक दो तीन" is one
    run); any other word does. start/end are positions in the original text."""
    norm = text.lower().translate(_DEVANAGARI_DIGITS)   # same length as text
    runs: list[tuple[int, int, str, int]] = []
    cur: list = []   # [start, end, digits, count]
    repeat = 1
    for m in _TOKEN.finditer(norm):
        tok = m.group()
        if tok in _REPEAT:
            repeat = _REPEAT[tok]
            if not cur:
                cur = [m.start(), m.end(), "", 0]
            continue
        digits = _token_digits(tok, repeat)
        repeat = 1
        if digits is None:
            if cur and cur[2]:
                runs.append(tuple(cur))
            cur = []
            continue
        if not cur:
            cur = [m.start(), m.end(), "", 0]
        cur[1], cur[2], cur[3] = m.end(), cur[2] + digits, cur[3] + 1
    if cur and cur[2]:
        runs.append(tuple(cur))
    return runs


def spoken_digits(text: str) -> str:
    """All digits the caller said, in order, whether written as digits or as words."""
    return "".join(r[2] for r in digit_runs(text))


def _group(digits: str) -> str:
    """Readable grouping: 10-digit phone numbers as 5+5, others unchanged."""
    return f"{digits[:5]} {digits[5:]}" if len(digits) == 10 else digits


def annotate_digits(text: str, min_digits: int = 4) -> str:
    """For the LLM: add the exact digits after a long spoken number, so it
    doesn't have to count words (it miscounted in tests: "12 digits" for 13).
    Only for runs of 4+ digits, i.e. phone-number-like input."""
    notes = [f"{_group(d)}, {len(d)} digits" for _, _, d, n in digit_runs(text) if len(d) >= min_digits]
    return text + "".join(f" [digits heard: {n}]" for n in notes)


def digits_for_display(text: str, min_digits: int = 3) -> str:
    """For the console: show spoken numbers of 3+ digits as digits.
    "Nine eightseven six five" -> "98765". Counted in digits, not words, so a
    glued "threefourfive" counts as 3. Short ones ("do baje") are left alone,
    because "do" also means "give"."""
    out, last = [], 0
    for start, end, digits, n in digit_runs(text):
        if len(digits) < min_digits or not re.search(r"[^\d\s,.:\-‐-—]", text[start:end]):
            continue     # too short, or already written in digits ("10:30", "108"): leave as is
        out += [text[last:start], _group(digits)]
        last = end
    return "".join(out) + text[last:]


def was_said(phone: str, caller_text: str) -> bool:
    """True if the phone's 10 digits appear, in order and together, in what the caller said."""
    digits = normalise(phone)
    return bool(digits) and digits in spoken_digits(caller_text)
