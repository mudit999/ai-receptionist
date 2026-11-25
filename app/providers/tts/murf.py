"""Murf Falcon TTS as a vendor-neutral TTSSpec.

Murf voice IDs: run `python scripts/murf_voices.py` to list Hindi/Indian-English
voices available to your key, then set MURF_VOICE_ID in .env.
India region endpoint is the default (lower latency for Indian callers).
"""
from app.config import Settings
from app.core.specs import TTSSpec


def build(s: Settings) -> TTSSpec:
    if not s.murf_api_key:
        raise RuntimeError("MURF_API_KEY is not set")
    if not s.murf_voice_id:
        raise RuntimeError("MURF_VOICE_ID is not set (see scripts/murf_voices.py)")
    return TTSSpec(
        provider="murf",
        voice=s.murf_voice_id,
        locale=s.murf_locale,
        api_key=s.murf_api_key,
        model=s.murf_model,
        sample_rate=24000,
        extra={"base_url": s.murf_ws_url},
    )
