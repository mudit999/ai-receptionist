"""Agora Conversational AI Engine as a VoicePlatform.

Everything Agora-specific lives in this file (plus web/ for the browser
client). It translates our vendor-neutral specs into Agora's /join request.

Auth: we use "app credentials" mode — only App ID + App Certificate. A token
with RTC + RTM + ConvoAI privileges, built for the agent's uid and channel,
both authenticates the REST call and lets the agent join the channel.
Docs: https://docs.agora.io/en/ai/build/start-stop-agent
"""
from __future__ import annotations

import secrets
from typing import Any, Callable

import httpx
from agora_agent.agentkit.token import generate_client_token, generate_convo_ai_token

from app.config import Settings
from app.core.ports import UnsupportedProvider
from app.core.specs import AgentSpec, ClientSession, RunningAgent, STTSpec, TTSSpec

AGENT_UID = 1000
CALLER_UID = 2000


# ---- spec -> Agora config translators -------------------------------------
# To support a new TTS/STT on Agora, add one function and register it below.

def _tts_murf(t: TTSSpec) -> dict[str, Any]:
    # https://docs.agora.io/en/ai/models/tts/murf
    params: dict[str, Any] = {
        "api_key": t.api_key,
        "voiceId": t.voice,
        "locale": t.locale,
        "model": t.model or "FALCON",
        "sample_rate": t.sample_rate or 24000,
        "rate": 0,
        "pitch": 0,
    }
    if t.extra.get("base_url"):
        params["base_url"] = t.extra["base_url"]
    return {"vendor": "murf", "params": params}


def _tts_sarvam(t: TTSSpec) -> dict[str, Any]:
    # https://docs.agora.io/en/ai/models/tts/sarvam
    params: dict[str, Any] = {
        "api_subscription_key": t.api_key,
        "speaker": t.voice,
        "target_language_code": t.locale,
        "model": t.model or "bulbul:v3",
        "speech_sample_rate": t.sample_rate or 24000,
        # Off: our brain already turns digits into Hindi words (app/brain/speech.py);
        # Sarvam normalising them again could garble times and phone numbers.
        "enable_preprocessing": False,
    }
    if "pace" in t.extra:
        params["pace"] = t.extra["pace"]
    return {"vendor": "sarvam", "params": params}


DEEPGRAM_WS_URL = "wss://api.deepgram.com/v1/listen"


def _stt_deepgram(s: STTSpec) -> dict[str, Any]:
    # https://docs.agora.io/en/ai/models/asr/deepgram  (params.url is required)
    params: dict[str, Any] = {
        "url": DEEPGRAM_WS_URL,
        "model": s.model or "nova-3",
        "language": s.language,
    }
    cfg: dict[str, Any] = {"vendor": "deepgram", "params": params}
    if s.api_key:
        params["api_key"] = s.api_key
    else:
        cfg["credential_mode"] = "managed"      # Agora-provided Deepgram
    return cfg


def _stt_sarvam(s: STTSpec) -> dict[str, Any]:
    # https://docs.agora.io/en/ai/models/asr/sarvam
    return {"vendor": "sarvam", "params": {"api_key": s.api_key, "language": s.language}}


TTS_TRANSLATORS: dict[str, Callable[[TTSSpec], dict]] = {"murf": _tts_murf, "sarvam": _tts_sarvam}
STT_TRANSLATORS: dict[str, Callable[[STTSpec], dict]] = {
    "deepgram": _stt_deepgram,
    "sarvam": _stt_sarvam,
}


def build_join_body(channel: str, agent_token: str, spec: AgentSpec) -> dict[str, Any]:
    """Pure function (no network) so it can be unit-tested."""
    if spec.tts.provider not in TTS_TRANSLATORS:
        raise UnsupportedProvider(f"Agora adapter has no TTS mapping for '{spec.tts.provider}'")
    if spec.stt.provider not in STT_TRANSLATORS:
        raise UnsupportedProvider(f"Agora adapter has no STT mapping for '{spec.stt.provider}'")

    return {
        "name": spec.name,
        "properties": {
            "channel": channel,
            "token": agent_token,
            "agent_rtc_uid": str(AGENT_UID),
            "remote_rtc_uids": [str(CALLER_UID)],
            "enable_string_uid": False,
            "idle_timeout": spec.idle_timeout_s,
            "asr": STT_TRANSLATORS[spec.stt.provider](spec.stt),
            "llm": {
                # Our brain endpoint. Agora streams the conversation to it in
                # OpenAI Chat Completions format and speaks whatever comes back.
                "url": spec.brain.url,
                "api_key": spec.brain.api_key,
                "style": "openai",
                "system_messages": [],        # the brain owns the system prompt
                "greeting_message": spec.brain.greeting,
                "failure_message": spec.brain.failure_message,
                "max_history": spec.brain.max_history,
                "params": {"model": "receptionist-brain"},
            },
            "tts": TTS_TRANSLATORS[spec.tts.provider](spec.tts),
            # https://docs.agora.io/en/api-reference/api-ref/conversational-ai/join
            # (turn_detection.config; defaults are 160 ms to interrupt and 640 ms of silence)
            "turn_detection": {
                "config": {
                    "start_of_speech": {
                        "mode": "vad",
                        "vad_config": {
                            "interrupt_duration_ms": 160,
                            "speaking_interrupt_duration_ms": spec.barge_in_min_speech_ms,
                            "prefix_padding_ms": 800,
                        },
                    },
                    "end_of_speech": {
                        "mode": "vad",
                        "vad_config": {"silence_duration_ms": spec.end_of_speech_silence_ms},
                    },
                },
            },
        },
    }


class AgoraPlatform:
    name = "agora"

    def __init__(self, s: Settings):
        if not (s.agora_app_id and s.agora_app_certificate):
            raise RuntimeError("AGORA_APP_ID and AGORA_APP_CERTIFICATE must be set")
        self._s = s

    def _agent_token(self, channel: str) -> str:
        return generate_convo_ai_token(
            app_id=self._s.agora_app_id,
            app_certificate=self._s.agora_app_certificate,
            channel_name=channel,
            uid=AGENT_UID,
        )

    def create_client_session(self) -> ClientSession:
        channel = f"call-{secrets.token_hex(6)}"
        token = generate_client_token(
            app_id=self._s.agora_app_id,
            app_certificate=self._s.agora_app_certificate,
            channel_name=channel,
            uid=CALLER_UID,
            token_expire=3600,
        )
        return ClientSession(
            platform=self.name,
            session_id=channel,
            data={"appId": self._s.agora_app_id, "channel": channel, "uid": CALLER_UID, "token": token},
        )

    async def start_agent(self, session: ClientSession, spec: AgentSpec) -> RunningAgent:
        channel = session.session_id
        token = self._agent_token(channel)
        body = build_join_body(channel, token, spec)
        url = f"{self._s.agora_api_base}/projects/{self._s.agora_app_id}/join"
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                r = await client.post(url, json=body, headers={"Authorization": f"agora token={token}"})
        except httpx.HTTPError as e:
            raise RuntimeError(f"Could not reach Agora: {e}") from e
        if r.status_code != 200:
            raise RuntimeError(f"Agora join failed ({r.status_code}): {r.text}")
        return RunningAgent(platform=self.name, session_id=channel, agent_id=r.json()["agent_id"])

    async def stop_agent(self, agent: RunningAgent) -> None:
        token = self._agent_token(agent.session_id)
        url = f"{self._s.agora_api_base}/projects/{self._s.agora_app_id}/agents/{agent.agent_id}/leave"
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(url, headers={"Authorization": f"agora token={token}"})
        if r.status_code not in (200, 404):
            raise RuntimeError(f"Agora leave failed ({r.status_code}): {r.text}")
