"""Deterministic emergency guard, run BEFORE the LLM.

Why not rely on the prompt alone? The LLM might be slow, fail, or get it wrong.
A keyword check is instant and predictable. It errs toward false alarms,
which is the right side to err on for a clinic.
"""
import re

_EMERGENCY_TERMS = [
    # English
    r"chest pain", r"heart attack", r"can'?t breathe", r"cannot breathe", r"breathing (problem|trouble|difficulty)",
    r"unconscious", r"fainted", r"not breathing", r"heavy bleeding", r"bleeding (a lot|heavily)", r"stroke",
    # Hinglish (Latin)
    r"seene mein dard", r"sine me dard", r"saans (nahi|nahin|lene mein)", r"behosh", r"khoon (bahut|ruk nahi)",
    # Hindi (Devanagari)
    r"सीने में दर्द", r"छाती में दर्द", r"सांस नहीं", r"साँस नहीं", r"सांस लेने में", r"साँस लेने में",
    r"बेहोश", r"बहुत खून", r"खून बह", r"दिल का दौरा",
]
_PATTERN = re.compile("|".join(_EMERGENCY_TERMS), re.IGNORECASE)


def is_emergency(text: str) -> bool:
    return bool(_PATTERN.search(text or ""))
