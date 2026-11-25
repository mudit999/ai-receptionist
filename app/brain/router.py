"""OpenAI-compatible POST /llm/chat/completions that the voice platform calls.

Agora's custom-LLM contract (https://docs.agora.io/en/ai/build/custom-model-integration/custom-llm):
streaming only, Server-Sent Events, `data: <chunk json>` lines, ending with `data: [DONE]`.
Any platform that supports a "custom OpenAI-compatible LLM" can use the same endpoint.
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.brain import guardrails, llm
from app.brain.memory import call_memory
from app.brain.hinglish import to_hinglish
from app.brain.speech import SpeechStream
from app.brain.spoken_times import times_and_dates_for_display
from app.brain.transcript import is_unclear, strip_foreign
from app.brain.phone import annotate_digits, digits_for_display
from app.brain.prompts import (EMERGENCY_REPLY, OFF_TOPIC_CLOSING, TIME_LIMIT_GOODBYE, UNCLEAR_REPLY,
                               system_prompt)
from app.brain.safety import is_emergency
from app.brain.store import TZ

log = logging.getLogger("brain")

# Safety net for rambling: the prompt asks for 1-2 sentences, but in one test
# call the model glued several replies together. Speech stops after this many.
MAX_SENTENCES = 3
MAX_HISTORY = 12
# A sentence ends at । ? ! or "..." / "." followed by a space, but not after
# "Dr." / "डॉ." (we only count "." once the next character has arrived).
_SENTENCE_END = re.compile(r"[।?!]+|(?<!डॉ)(?<![Dd]r)\.+(?=\s)")


def _cut_after_sentences(text: str, n: int) -> int | None:
    """Index just after the n-th sentence end in text, or None if there are fewer."""
    for i, m in enumerate(_SENTENCE_END.finditer(text), start=1):
        if i == n:
            return m.end()
    return None


def _chunk(cid: str, content: str | None = None, finish: str | None = None) -> str:
    delta = {"role": "assistant", "content": content} if content is not None else {}
    body = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": "receptionist-brain",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(body, ensure_ascii=False)}\n\n"


def _clean_history(messages: list[dict]) -> list[dict]:
    """Keep only user/assistant text from the platform; we supply our own system prompt."""
    out = []
    for m in messages:
        if m.get("role") not in ("user", "assistant"):
            continue
        content = m.get("content")
        if isinstance(content, list):   # multimodal parts -> text only
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        if content:
            out.append({"role": m["role"], "content": content})
    return out


def _for_screen(text: str) -> str:
    """What the console shows: times, dates and numbers as digits, Hindi in
    Hinglish (Latin letters). The voice is unaffected; the original text is
    kept in the event too. Times first, so "एक बजे" becomes 1:00 PM, not "1 baje"."""
    text = to_hinglish(digits_for_display(times_and_dates_for_display(text)))
    # The LLM writes 24-hour times ("17:00"); show them as "5:00 PM".
    return re.sub(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:]|\s*[AaPp][Mm])",
                  lambda m: f"{int(m[1]) % 12 or 12}:{m[2]} {'PM' if int(m[1]) >= 12 else 'AM'}", text)


def _json_or_text(s: str):
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return s


def build_router(model: llm.ChatModel, tools, brain_api_key: str, calls=None) -> APIRouter:
    """calls: an app.calls.CallLog. When given, every turn is recorded for the console."""
    router = APIRouter()

    @router.post("/llm/chat/completions")
    async def chat_completions(request: Request, authorization: str = Header(default="")):
        if brain_api_key and authorization != f"Bearer {brain_api_key}":
            raise HTTPException(401, "bad api key")
        body = await request.json()
        if body.get("stream") is False:
            raise HTTPException(400, "chat completions require streaming")

        raw = body.get("messages", [])
        history = _clean_history(raw)
        last_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
        # _clean_history drops empty messages, so check the raw last message:
        # if it is a blank user turn, last_user above would be the caller's
        # *previous* sentence, and the agent would answer it a second time.
        blank_turn = not raw or (raw[-1].get("role") == "user" and not _clean_history([raw[-1]]))
        log.info("caller: %s", last_user)
        cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"

        # Which call is this? We put ?call=<id> on the brain URL we give the
        # platform. If it's missing (a platform that drops query strings),
        # fall back to the newest call still running: fine for one test call
        # at a time, not for many parallel calls.
        call_id = request.query_params.get("call") or (calls.latest_active() if calls else None)

        def emit(kind: str, **data):
            if calls and call_id:
                calls.emit(call_id, kind, **data)

        last_partial = [0.0]

        def publish_partial(text: str, force: bool = False):
            """Live agent text for the console, at most ~5 times a second."""
            now = time.perf_counter()
            if calls and call_id and text and (force or now - last_partial[0] > 0.2):
                last_partial[0] = now
                calls.publish(call_id, "agent_partial", display=_for_screen(text))

        def on_tool(name: str, args: str, result: str):
            emit("tool", name=name, args=_json_or_text(args), result=_json_or_text(result))

        # Agora's history: kept so we can see exactly what the LLM was given
        # (e.g. to debug glued-together replies). Not shown in the console.
        emit("request", messages=raw)

        if blank_turn or not last_user.strip():
            # A blank turn: STT heard a noise (breath, echo, background) but no
            # words. Calling the LLM here made it invent a second greeting, so
            # reply with nothing and keep listening.
            log.info("blank caller turn ignored")
            emit("ignored", reason="blank caller turn")

            async def nothing():
                yield _chunk(cid, finish="stop")
                yield "data: [DONE]\n\n"
            return StreamingResponse(nothing(), media_type="text/event-stream")

        emit("caller", text=last_user, display=_for_screen(last_user))

        if is_unclear(last_user) and not is_emergency(last_user):
            # STT heard another language/script (e.g. Turkish or Persian for Hindi
            # speech). Ask to repeat instead of letting the LLM guess.
            log.info("unclear transcript, asking caller to repeat")
            emit("unclear", text=last_user)

            async def repeat_please():
                try:
                    yield _chunk(cid, UNCLEAR_REPLY)
                    yield _chunk(cid, finish="stop")
                    yield "data: [DONE]\n\n"
                finally:
                    emit("agent", text=UNCLEAR_REPLY, display=_for_screen(UNCLEAR_REPLY),
                         spoken=UNCLEAR_REPLY, interrupted=False, capped=False)
            return StreamingResponse(repeat_please(), media_type="text/event-stream")

        # Guardrail: calls have a maximum length. Emergencies are always answered.
        past = calls.events(call_id) if calls and call_id else []
        if past and not is_emergency(last_user) and guardrails.over_time(past, datetime.now(TZ)):
            log.warning("call over %d minutes: ending", guardrails.MAX_CALL_MINUTES)

            async def time_up():
                try:
                    yield _chunk(cid, TIME_LIMIT_GOODBYE)
                    yield _chunk(cid, finish="stop")
                    yield "data: [DONE]\n\n"
                finally:
                    emit("agent", text=TIME_LIMIT_GOODBYE, display=_for_screen(TIME_LIMIT_GOODBYE),
                         spoken=TIME_LIMIT_GOODBYE, interrupted=False, capped=False, guard="time-limit")
                    emit("guardrail", type="time-limit", end=True, minutes=guardrails.MAX_CALL_MINUTES)
            return StreamingResponse(time_up(), media_type="text/event-stream")

        # The LLM gets exact digits next to long spoken numbers, so it doesn't
        # have to count number words itself (see phone.annotate_digits).
        # Only the last MAX_HISTORY messages: each turn's size counts against the
        # LLM's tokens-per-minute limit (Groq free tier: 8000). Older facts that
        # matter (bookings, availability) come from the memory note instead.
        # Foreign-script words (STT mishearing) are dropped from what the LLM reads.
        llm_history = [{**m, "content": annotate_digits(strip_foreign(m["content"]) or m["content"])}
                       if m["role"] == "user" else m
                       for m in history[-MAX_HISTORY:]]

        async def events():
            t0 = time.perf_counter()
            first_ms = None
            said = ""          # what the LLM wrote (digits): shown on screen
            spoken = ""        # what the voice got (numbers as Hindi words)
            capped = False
            stats: dict = {}   # tokens used, rate-limit wait
            interrupted = True     # stays True if the platform hangs up mid-reply (caller barged in)
            lead = guardrails.LeadingTag()   # strips [off-topic] / [abuse] before the voice
            end_call = False

            async def untagged(stream):
                async for piece in stream:
                    if out := lead.feed(piece):
                        yield out
                if out := lead.flush():
                    yield out

            try:
                if is_emergency(last_user):
                    log.warning("emergency guard triggered")
                    emit("emergency", text=last_user)
                    said = EMERGENCY_REPLY
                    yield _chunk(cid, EMERGENCY_REPLY)
                else:
                    today = datetime.now(TZ).strftime("%A, %d %B %Y, %H:%M")
                    # Memory: what the tools did earlier in this call (Agora only sends spoken text).
                    memory = call_memory(calls.events(call_id)) if calls and call_id else ""
                    prompt = system_prompt(today, datetime.now(TZ))
                    msgs = [{"role": "system", "content": prompt + memory}, *llm_history]
                    def on_trim():
                        nonlocal capped
                        capped = True

                    def on_stats(key: str, value: float):
                        # tokens add up over tool rounds; shown in the console per turn
                        stats[key] = stats.get(key, 0) + value

                    sent = 0   # how much of `said` has been streamed to the platform
                    # The LLM writes numbers as digits; the voice gets them as Hindi words.
                    speech = SpeechStream()

                    def speak(text: str):
                        nonlocal spoken
                        out = speech.feed(text)
                        spoken += out
                        return out

                    async for piece in untagged(llm.reply(model, tools, msgs, on_tool=on_tool,
                                                          on_trim=on_trim, on_stats=on_stats)):
                        if first_ms is None:
                            first_ms = round((time.perf_counter() - t0) * 1000)
                            log.info("brain first token after %d ms", first_ms)
                            # Guardrail: the tag is known before anything is spoken. If this
                            # turn reaches the limit, say the goodbye instead of the reply.
                            if lead.tag and (bye := guardrails.goodbye_if_limit(lead.tag, past)):
                                log.warning("guardrail limit reached (%s): ending call", lead.tag)
                                said, end_call = bye, True
                                if out := speak(bye):
                                    yield _chunk(cid, out)
                                break
                        said += piece
                        publish_partial(said)
                        cut = _cut_after_sentences(said, MAX_SENTENCES)
                        if cut is None:
                            if out := speak(said[sent:]):
                                yield _chunk(cid, out)
                            sent = len(said)
                            continue
                        # The allowed sentences are complete: speak up to there.
                        if cut > sent:
                            if out := speak(said[sent:cut]):
                                yield _chunk(cid, out)
                            sent = cut
                        # Only a real overrun counts: more words after the last
                        # allowed sentence. A reply that simply ends there is fine.
                        if said[cut:].strip():
                            said = said[:cut]
                            capped = True
                            log.warning("reply capped at %d sentences", MAX_SENTENCES)
                            break
                    # Backup: the model declined but forgot the tag. Count it anyway; if it
                    # reaches the limit, close the call politely after the refusal.
                    if not lead.tag and not end_call and guardrails.looks_like_refusal(said):
                        lead.tag = "off-topic"
                        if guardrails.goodbye_if_limit("off-topic", past):
                            end_call = True
                            said += " " + OFF_TOPIC_CLOSING
                            if out := speak(said[sent:]):
                                yield _chunk(cid, out)
                            sent = len(said)
                    if rest := speech.flush():
                        spoken += rest
                        yield _chunk(cid, rest)
                yield _chunk(cid, finish="stop")
                yield "data: [DONE]\n\n"
                interrupted = False
            except Exception as e:
                interrupted = False
                log.exception("brain failed")
                emit("error", message=f"{type(e).__name__}: {e}")
                # Platform will speak its failure_message
                yield "data: [DONE]\n\n"
            finally:
                # Runs even when the stream is cancelled, so a cut-off reply
                # still shows in the console (marked as interrupted).
                if said:
                    log.info("agent: %s%s", said, " [interrupted]" if interrupted else "")
                    emit("agent", text=said, display=_for_screen(said), spoken=spoken or said,
                         first_token_ms=first_ms, interrupted=interrupted, capped=capped,
                         guard=lead.tag, **stats)
                if lead.tag:
                    emit("guardrail", type=lead.tag, end=end_call,
                         count=guardrails.count_before(lead.tag, past) + 1,
                         limit=guardrails.limit_for(lead.tag))

        return StreamingResponse(events(), media_type="text/event-stream")

    return router
