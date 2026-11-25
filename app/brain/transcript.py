"""Sanity checks on what speech-to-text heard, before the LLM sees it.

Callers speak Hindi, English or Hinglish, so real transcripts use Devanagari
and plain Latin letters. In a test call with Deepgram language=multi, Hindi
speech came back as Turkish ("İki sınavım var"), Persian ("ده حسابم ابر")
and Kannada ("ಅಪಾಯಿಂಟ್ ಮೆಂಟ್"). The LLM then just repeated its question.

- Mostly foreign letters  -> treat the turn as unclear: ask to repeat, no LLM call.
- A few foreign words     -> drop them and keep the rest
  ("बाइस November को मैं लेना चाहूंगा.ಅಪಾಯಿಂಟ್ ಮೆಂಟ್." keeps the date).
"""
from __future__ import annotations

import re
import unicodedata

UNCLEAR_SHARE = 0.5   # half or more of the words foreign -> unclear


def _foreign(ch: str) -> bool:
    """A letter that isn't plain English (ASCII) or Devanagari."""
    return (unicodedata.category(ch).startswith("L") and not ch.isascii()
            and not "ऀ" <= ch <= "ॿ")


def foreign_share(text: str) -> float:
    """Share of words with at least one foreign letter. Counted per word, because
    Turkish is mostly plain Latin letters ("Doktor annem dışarı mı?")."""
    words = [w for w in text.split() if any(unicodedata.category(c).startswith("L") for c in w)]
    return sum(any(map(_foreign, w)) for w in words) / len(words) if words else 0.0


def is_unclear(text: str) -> bool:
    return foreign_share(text) >= UNCLEAR_SHARE


def strip_foreign(text: str) -> str:
    """Remove words containing foreign letters; keep Hindi and English."""
    kept = re.sub(r"\S*[^\s\x00-\x7Fऀ-ॿ -⁯₹]\S*", "", text)
    return re.sub(r"\s{2,}", " ", kept).strip()
