"""Sarvam STT: built for Indian languages; likely better on Hinglish. Needs a key."""
from app.config import Settings
from app.core.specs import STTSpec


def build(s: Settings) -> STTSpec:
    if not s.sarvam_api_key:
        raise RuntimeError("SARVAM_API_KEY is not set")
    lang = s.stt_language if "-" in s.stt_language else "hi-IN"
    return STTSpec(provider="sarvam", language=lang, api_key=s.sarvam_api_key)
