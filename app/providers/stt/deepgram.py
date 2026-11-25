"""Deepgram STT. With no DEEPGRAM_API_KEY, Agora's managed Deepgram is used
(no extra account needed). Good for a first run; compare with Sarvam for Hinglish."""
from app.config import Settings
from app.core.specs import STTSpec


def build(s: Settings) -> STTSpec:
    return STTSpec(
        provider="deepgram",
        language=s.stt_language,
        api_key=s.deepgram_api_key,
        model=s.deepgram_model,
    )
