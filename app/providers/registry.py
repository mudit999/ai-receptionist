"""The plug board: picks each provider from .env.

    VOICE_PLATFORM=agora   TTS_PROVIDER=murf|sarvam   STT_PROVIDER=deepgram|sarvam

Adding a provider = add a module and one line in the dict below.
"""
from __future__ import annotations

from typing import Callable

from app.brain.prompts import FAILURE_MESSAGE, GREETING
from app.config import Settings
from app.core.ports import VoicePlatform
from app.core.specs import AgentSpec, BrainSpec, STTSpec, TTSSpec
from app.providers.stt import deepgram, sarvam
from app.providers.tts import murf
from app.providers.tts import sarvam as sarvam_tts


def _agora(s: Settings) -> VoicePlatform:
    from app.providers.platforms.agora import AgoraPlatform   # lazy: only load what's used
    return AgoraPlatform(s)


PLATFORMS: dict[str, Callable[[Settings], VoicePlatform]] = {"agora": _agora}
TTS: dict[str, Callable[[Settings], TTSSpec]] = {"murf": murf.build, "sarvam": sarvam_tts.build}
STT: dict[str, Callable[[Settings], STTSpec]] = {"deepgram": deepgram.build, "sarvam": sarvam.build}


def _pick(table: dict, key: str, kind: str):
    try:
        return table[key]
    except KeyError:
        raise RuntimeError(f"Unknown {kind} '{key}'. Options: {', '.join(table)}") from None


def build_platform(s: Settings) -> VoicePlatform:
    return _pick(PLATFORMS, s.voice_platform, "VOICE_PLATFORM")(s)


def build_agent_spec(s: Settings, call_id: str | None = None) -> AgentSpec:
    """call_id is added to the brain URL (?call=...) so each brain request can be
    matched to its call in the console. Plain query string: works on any platform."""
    if not s.public_base_url:
        raise RuntimeError("PUBLIC_BASE_URL is not set (the platform's cloud must reach /llm)")
    return AgentSpec(
        # Agora allows one running agent per name, so a leftover agent from an
        # earlier call (e.g. after a server restart) would block every new call.
        name=f"receptionist-{call_id}" if call_id else "receptionist",
        stt=_pick(STT, s.stt_provider, "STT_PROVIDER")(s),
        tts=_pick(TTS, s.tts_provider, "TTS_PROVIDER")(s),
        brain=BrainSpec(
            url=f"{s.public_base_url}/llm/chat/completions" + (f"?call={call_id}" if call_id else ""),
            api_key=s.brain_api_key,
            greeting=GREETING,
            failure_message=FAILURE_MESSAGE,
        ),
    )
