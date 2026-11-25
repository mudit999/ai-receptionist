"""Vendor-neutral descriptions of each stage of a voice call.

Why this file exists
--------------------
Providers (Murf, Sarvam, Deepgram...) describe *what* they want ("Murf voice X,
locale hi-IN"). Platforms (Agora today, maybe LiveKit/Pipecat/Vapi tomorrow)
decide *how* to wire that into their own API format.

So swapping Murf for another TTS = write one new provider file.
Swapping Agora for another platform = write one new platform file that knows
how to translate these specs. Nothing else in the app changes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TTSSpec:
    provider: str                 # "murf", "sarvam", ...
    voice: str
    locale: str
    api_key: str = ""
    model: str | None = None
    sample_rate: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)   # provider-specific knobs


@dataclass(frozen=True)
class STTSpec:
    provider: str                 # "deepgram", "sarvam", ...
    language: str                 # e.g. "hi-IN", "hi", "multi"
    api_key: str = ""             # empty => platform-managed credentials, if supported
    model: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BrainSpec:
    """Where the platform should send transcripts to get a reply.

    This is OUR server (app/brain), exposed as an OpenAI-compatible
    /chat/completions endpoint. Prompt, tools and business logic live there,
    so they survive any platform swap.
    """
    url: str
    api_key: str
    greeting: str
    failure_message: str
    max_history: int = 20


@dataclass(frozen=True)
class AgentSpec:
    name: str
    stt: STTSpec
    tts: TTSSpec
    brain: BrainSpec
    idle_timeout_s: int = 120
    # Turn taking (vendor-neutral; each platform maps these to its own settings).
    # How long the caller must be silent before their turn counts as finished.
    # Too short and a pause mid-sentence ("my number is ... 98765") splits the turn.
    end_of_speech_silence_ms: int = 1000
    # How long the caller must speak to interrupt the agent while it is talking.
    # Too short and a breath, a cough or echo cuts the agent off (it cut the greeting).
    barge_in_min_speech_ms: int = 400


@dataclass(frozen=True)
class ClientSession:
    """What a caller-side client (the browser test page) needs to join a call."""
    platform: str
    session_id: str
    data: dict[str, Any]          # platform-specific join info (app id, token, channel...)


@dataclass(frozen=True)
class RunningAgent:
    platform: str
    session_id: str
    agent_id: str
