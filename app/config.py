"""All settings come from environment variables (.env). No secrets in code."""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _get(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Settings:
    # Which plug is in each socket
    voice_platform: str = _get("VOICE_PLATFORM", "agora")
    tts_provider: str = _get("TTS_PROVIDER", "murf")
    stt_provider: str = _get("STT_PROVIDER", "deepgram")

    # Agora
    agora_app_id: str = _get("AGORA_APP_ID")
    agora_app_certificate: str = _get("AGORA_APP_CERTIFICATE")
    agora_api_base: str = _get("AGORA_API_BASE", "https://api.agora.io/api/conversational-ai-agent/v2")

    # Murf
    murf_api_key: str = _get("MURF_API_KEY")
    murf_voice_id: str = _get("MURF_VOICE_ID")
    murf_locale: str = _get("MURF_LOCALE", "hi-IN")
    murf_model: str = _get("MURF_MODEL", "FALCON")
    murf_ws_url: str = _get("MURF_WS_URL", "wss://in.api.murf.ai/v1/speech/stream-input")

    # STT
    stt_language: str = _get("STT_LANGUAGE", "hi")
    deepgram_api_key: str = _get("DEEPGRAM_API_KEY")   # empty => Agora-managed
    deepgram_model: str = _get("DEEPGRAM_MODEL", "nova-3")
    sarvam_api_key: str = _get("SARVAM_API_KEY")   # used for Sarvam STT and TTS

    # Sarvam TTS (Bulbul), when TTS_PROVIDER=sarvam
    sarvam_tts_speaker: str = _get("SARVAM_TTS_SPEAKER", "ritu")
    sarvam_tts_model: str = _get("SARVAM_TTS_MODEL", "bulbul:v3")
    sarvam_tts_language: str = _get("SARVAM_TTS_LANGUAGE", "hi-IN")
    sarvam_tts_pace: str = _get("SARVAM_TTS_PACE")   # 0.3–3.0, empty = Sarvam's default

    # Brain: the LLM that our endpoint calls (any OpenAI-compatible API)
    llm_base_url: str = _get("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    llm_api_key: str = _get("LLM_API_KEY")
    llm_model: str = _get("LLM_MODEL", "openai/gpt-oss-120b")
    # Backup LLM, used when the main one fails (rate limit, timeout). Optional;
    # any OpenAI-compatible API. Free tiers: test data only (may be used for training).
    fallback_llm_base_url: str = _get("FALLBACK_LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
    fallback_llm_api_key: str = _get("FALLBACK_LLM_API_KEY")
    fallback_llm_model: str = _get("FALLBACK_LLM_MODEL")

    # Our public URL (ngrok) so the platform's cloud can reach /llm/chat/completions
    public_base_url: str = _get("PUBLIC_BASE_URL").rstrip("/")
    brain_api_key: str = _get("BRAIN_API_KEY", "change-me")

    db_path: str = _get("DB_PATH", "receptionist.db")


settings = Settings()
