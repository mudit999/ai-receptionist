"""The thinking part of the brain: an LLM plus a tool loop.

The LLM itself is pluggable: any OpenAI-compatible API works (Groq, OpenAI,
Anthropic's OpenAI-compatible endpoint, a local model...). Set LLM_BASE_URL,
LLM_API_KEY and LLM_MODEL in .env.

Flow per caller turn:
  stream LLM -> speak text as it arrives
  if the LLM asked for tools -> run them -> stream LLM again (max N rounds)
The platform never sees tool calls; it only receives the spoken text.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import AsyncIterator, Callable, Protocol

from openai import AsyncOpenAI, RateLimitError

from app.brain.tools import SCHEMAS, Tools

log = logging.getLogger("brain")
MAX_TOOL_ROUNDS = 4
# Tools whose result the caller must hear about in the same turn.
ANNOUNCE_TOOLS = {"book_appointment", "cancel_appointment", "transfer_to_human"}


@dataclass
class ToolCall:
    id: str = ""
    name: str = ""
    arguments: str = ""
    # Provider-specific data to send back with the call. Gemini puts a
    # "thought_signature" here and rejects the next request without it.
    extra: dict | None = None


@dataclass
class StreamEvent:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)   # set only on the final event
    trimmed: bool = False      # set on the final event if extra answer bursts were dropped
    retried_after: float = 0   # seconds waited before a retry after a rate limit (first event)
    tokens: int = 0            # tokens this request used, when the provider reports it (final event)
    fallback: bool = False     # this answer came from the backup LLM (first event)


class ChatModel(Protocol):
    def stream(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[StreamEvent]: ...


# A voice caller can't wait: fail fast and let the platform say its failure
# message, instead of silently retrying for 25 seconds (seen in a test call,
# caused by Groq rate limits: HTTP 429 + automatic SDK retries).
LLM_TIMEOUT_S = 8.0
# A rate limit that clears within this many seconds is worth one short wait
# (Groq said "try again in 3.3s" in a test call); longer waits fail fast.
MAX_RATE_LIMIT_WAIT_S = 4.0


class OpenAICompatibleModel:
    def __init__(self, base_url: str, api_key: str, model: str, wait_on_rate_limit: bool = True):
        # max_retries=0: no hidden retries. Errors surface right away, are
        # logged, and show in the console ("Brain failed: RateLimitError ...").
        self.client = AsyncOpenAI(base_url=base_url, api_key=api_key,
                                  timeout=LLM_TIMEOUT_S, max_retries=0)
        self.model = model
        # With a backup LLM there's no point waiting: switching is faster.
        self.wait_on_rate_limit = wait_on_rate_limit

    async def _create(self, messages, tools):
        return await self.client.chat.completions.create(
            model=self.model, messages=messages, tools=tools, stream=True,
        )

    async def stream(self, messages, tools):
        try:
            resp = await self._create(messages, tools)
        except RateLimitError as e:
            wait = _retry_after(e)
            if not self.wait_on_rate_limit or wait is None or wait > MAX_RATE_LIMIT_WAIT_S:
                raise
            log.warning("rate limited; retrying once after %.1f s", wait)
            await asyncio.sleep(wait + 0.2)
            resp = await self._create(messages, tools)
            yield StreamEvent(retried_after=round(wait, 1))
        calls: dict[int, ToolCall] = {}
        # Reasoning models (gpt-oss) sometimes answer, go back to "thinking",
        # then answer again, up to 17 times in one turn (reproduced from a
        # real call). A clean answer is always one burst, so we speak only
        # the first burst of text and drop the rest. Tool calls still count.
        spoke = muted = trimmed = False
        tokens = 0
        async for chunk in resp:
            usage = getattr(chunk, "usage", None) or ((chunk.model_extra or {}).get("x_groq") or {}).get("usage")
            if usage:
                tokens = (usage.get("total_tokens") if isinstance(usage, dict) else usage.total_tokens) or tokens
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if spoke and (delta.model_extra or {}).get("reasoning"):
                muted = True
            if delta.content:
                if muted:
                    trimmed = True
                    continue
                spoke = True
                yield StreamEvent(text=delta.content)
            for tc in delta.tool_calls or []:
                # Some providers (Gemini's OpenAI layer) may send whole tool
                # calls without an index: give each its own slot.
                idx = tc.index if tc.index is not None else len(calls)
                c = calls.setdefault(idx, ToolCall())
                if tc.id:
                    c.id = tc.id
                if tc.function and tc.function.name:
                    c.name += tc.function.name
                if tc.function and tc.function.arguments:
                    c.arguments += tc.function.arguments
                if (tc.model_extra or {}).get("extra_content"):
                    c.extra = tc.model_extra["extra_content"]
        if trimmed:
            log.warning("dropped extra answer bursts from the model")
        if calls or trimmed or tokens:
            yield StreamEvent(tool_calls=[calls[i] for i in sorted(calls)], trimmed=trimmed, tokens=tokens)


class FallbackModel:
    """Primary LLM first; if it fails before saying anything (rate limit,
    timeout, server error), the same request goes to the backup at once, so
    the caller hears an answer instead of the failure message (Groq's free
    tier ended two test calls on 20-21 Nov). If the backup fails too, the
    error is raised and the platform speaks its failure message."""

    def __init__(self, primary: ChatModel, backup: ChatModel):
        self.primary, self.backup = primary, backup

    async def stream(self, messages, tools):
        started = False
        try:
            async for ev in self.primary.stream(messages, tools):
                started = True
                yield ev
            return
        except Exception as e:  # noqa: BLE001 - any provider failure
            if started:
                raise   # half an answer was already spoken; can't switch mid-sentence
            log.warning("primary LLM failed (%s: %s); using backup", type(e).__name__, str(e)[:120])
        first = True
        async for ev in self.backup.stream(messages, tools):
            if first:
                ev.fallback, first = True, False
            yield ev


def build_model(settings) -> ChatModel:
    """The LLM as configured in .env: the main one, plus the backup when its
    key and model are set. Shared by the app and scripts (guardrail_eval.py),
    so they always talk to the LLM the same way."""
    if settings.fallback_llm_api_key and settings.fallback_llm_model:
        return FallbackModel(
            OpenAICompatibleModel(settings.llm_base_url, settings.llm_api_key, settings.llm_model,
                                  wait_on_rate_limit=False),
            OpenAICompatibleModel(settings.fallback_llm_base_url, settings.fallback_llm_api_key,
                                  settings.fallback_llm_model))
    return OpenAICompatibleModel(settings.llm_base_url, settings.llm_api_key, settings.llm_model)


OnTool = Callable[[str, str, str], None]   # (tool name, raw JSON args, JSON result)


def _succeeded(result: str) -> bool:
    try:
        r = json.loads(result)
    except ValueError:
        return False
    return bool(r.get("booked") or r.get("already_booked") or r.get("cancelled") or r.get("status"))


def _retry_after(e: RateLimitError) -> float | None:
    """Seconds the provider asks us to wait, from the header or the message text."""
    try:
        header = e.response.headers.get("retry-after")
        if header:
            return float(header)
    except (AttributeError, ValueError):
        pass
    m = re.search(r"try again in ([\d.]+)s", str(e))
    return float(m.group(1)) if m else None


async def reply(model: ChatModel, tools: Tools, messages: list[dict],
                on_tool: OnTool | None = None,
                on_trim: Callable[[], None] | None = None,
                on_stats: Callable[[str, float], None] | None = None) -> AsyncIterator[str]:
    """Yield spoken text for one caller turn, running tools as needed.

    on_tool is called after each tool runs, so the caller (the router) can
    show it in the console without the tools knowing about calls at all."""
    msgs = list(messages)
    caller_text = "\n".join(m["content"] for m in messages if m.get("role") == "user")
    conversation = [m for m in messages if m.get("role") in ("user", "assistant")]
    for _ in range(MAX_TOOL_ROUNDS):
        calls: list[ToolCall] = []
        text = ""
        async for ev in model.stream(msgs, SCHEMAS):
            if ev.text:
                text += ev.text
                yield ev.text
            if ev.tool_calls:
                calls = ev.tool_calls
            if ev.trimmed and on_trim:
                on_trim()
            if on_stats and ev.retried_after:
                on_stats("retried_after", ev.retried_after)
            if on_stats and ev.tokens:
                on_stats("tokens", ev.tokens)
            if on_stats and ev.fallback:
                on_stats("fallback", 1)
        if not calls:
            return
        msgs.append({
            "role": "assistant",
            "content": text or None,
            "tool_calls": [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments},
                 **({"extra_content": c.extra} if c.extra else {})}
                for c in calls
            ],
        })
        announce = False
        for c in calls:
            result = tools.run(c.name, c.arguments, caller_text=caller_text, conversation=conversation)
            if on_tool:
                on_tool(c.name, c.arguments, result)
            msgs.append({"role": "tool", "tool_call_id": c.id, "content": result})
            announce = announce or (c.name in ANNOUNCE_TOOLS and _succeeded(result))
        if text.strip() and not announce:
            # The model already said something *and* called a tool that needs no
            # announcement (an availability check). Speaking again after it glued
            # a second answer on ("नंबर बताइए। नंबर बताइए।", seen in a test call).
            # The tool result is in the call log; the memory note gives it to the
            # model next turn. A *successful* booking/cancel must be announced, so
            # those still get their follow-up sentence; a refused one doesn't
            # ("नाम बताइए। नाम बताइए।" after a refused booking, 21 Nov).
            if on_trim:
                on_trim()
            return
    log.warning("tool loop hit MAX_TOOL_ROUNDS")
