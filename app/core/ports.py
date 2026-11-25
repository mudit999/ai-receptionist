"""The one interface a voice platform must implement.

A "voice platform" carries the caller's audio, runs STT and TTS, and calls our
brain for each reply. Agora Conversational AI is the first implementation.
"""
from __future__ import annotations

from typing import Protocol

from app.core.specs import AgentSpec, ClientSession, RunningAgent


class UnsupportedProvider(ValueError):
    """Raised when a platform can't wire a given STT/TTS provider."""


class VoicePlatform(Protocol):
    name: str

    def create_client_session(self) -> ClientSession:
        """Create a room/channel and credentials for a caller to join."""
        ...

    async def start_agent(self, session: ClientSession, spec: AgentSpec) -> RunningAgent:
        """Put the AI agent into the caller's session."""
        ...

    async def stop_agent(self, agent: RunningAgent) -> None:
        ...
