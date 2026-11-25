# Feature list

Ideas and requests to plan together. Bugs and test-call findings live in [issues.md](issues.md).

## Next up (to plan together)
- **A pre-flight check before a call.** On *Start call*, the server calls its own public URL (`PUBLIC_BASE_URL/llm`). If ngrok is down, the call doesn't start, and the console says "ngrok tunnel is down: start `ngrok http 8000`". This would have prevented 3 silent calls on 20 Nov.
- **Show Agora's agent events in the console** (speech-to-text errors, speech start and end), so failures aren't silent. Needs Agora's notification setup.

## Done
- **One-command start** (25 Nov): `./scripts/start.sh` runs uv sync, checks .env, pings both LLMs, starts ngrok and the server, verifies the brain through the tunnel; Ctrl+C stops all.
- **Guardrails** (24 Nov): code rules (real slots only, max 30 days ahead, 3 bookings per phone per day); the prompt declines off-topic, social or personal requests and role-change tricks, tagging them `[off-topic]`/`[abuse]` (a code backup catches untagged refusals); 3 off-topic turns in a row, a 2nd abusive turn, or 10 minutes end the call politely; a console chip for each. Check the prompt with `uv run python scripts/guardrail_eval.py` (31 tricky lines against the real LLM).
- **Sarvam voice option** (21 Nov): `TTS_PROVIDER=sarvam` uses Sarvam Bulbul (default voice anushka) with the same Sarvam key as STT; `TTS_PROVIDER=murf` switches back. To compare on calls.
- **Debug mode** (21 Nov): a toggle at the top right; flags, tool lines and timings only show when it's on. Bookings, cancellations, handovers and emergencies always show.
- **Backup LLM** (21 Nov): Gemini (or any OpenAI-compatible API) answers when Groq fails.
- **Per-doctor schedules** (21 Nov): each doctor can have their own days and hours (the clinic keeps its 2 doctors; 4 more were tried and removed to save tokens).
- **Mandatory details enforced in code** (21 Nov).
- **Appointments panel** (21 Nov): shows only bookings *made* today (by creation time, not appointment date), newest first, with a "booked 10:42 PM" line; fixed height with its own scroll. (Replaced the earlier one-page-per-appointment-day view.)
- **Conversation text** (21 Nov):
  - A: agent words appear in step with the voice;
  - B: split caller turns merge into one bubble;
  - C: live captions while the caller speaks (from Agora's data stream; not yet seen on a live call);
  - D: times, a Hinglish/हिंदी toggle, fade-in, thinking dots, a larger font.

## Backlog
- **"Show upcoming appointments" view**: bookings made on earlier days no longer appear in the console.
- **More doctors and specialties** when the LLM plan allows bigger prompts (each doctor adds ~100 tokens per request); the agent would then ask about the problem and suggest a specialist.
- **STT comparison script** (`scripts/stt_compare.py`): run the same recorded clips through Deepgram `hi`, Deepgram `multi` and Sarvam, and compare transcripts and digits side by side.
- **Smarter turn joining for phone numbers:** wait longer after asking for a phone number, or let the brain join a half-number turn with the next turn.
- **Cancel and reschedule flow:** find bookings by phone number, without needing the booking number.
- **A real staff handover:** a callback queue in the console instead of a log line.
- **Saved test scenarios:** run scripted conversations against the brain to compare prompts and LLMs.
- **Call summaries** at the end of each call.
- **Data retention** for saved transcripts (DPDP).
- **An LLM plan for real clinics:** Groq paid tier vs another provider (the free tier's 8000 tokens per minute is tight).
