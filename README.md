# AI Receptionist — POC (Agora + Sarvam, pluggable)

A clinic phone receptionist. **Agora Conversational AI** carries the audio and
connects the speech services. **Sarvam** does both: it hears the caller
(speech-to-text) and speaks the replies (Bulbul text-to-speech). Prompt, tools,
bookings and safety rules live in **our own brain endpoint**, so they survive
any vendor swap.

```
Browser / phone ──audio──► Agora cloud: Sarvam STT ─► OUR BRAIN ─► Sarvam TTS ──► caller
                                         POST /llm/chat/completions (SSE)
                                         ├─ emergency guard (before LLM)
                                         ├─ Groq LLM, Gemini backup if Groq fails
                                         ├─ booking checks in code (details, read-back)
                                         └─ tools → SQLite bookings
```

## The plug points

| Socket | Today | Lives in | To swap |
|---|---|---|---|
| Voice platform | Agora | `app/providers/platforms/agora.py`, `web/index.html` | New class implementing `VoicePlatform` (`app/core/ports.py`), register in `registry.py` |
| TTS | Sarvam Bulbul v3 (voice `ritu`); Murf Falcon also available | `app/providers/tts/` | `TTS_PROVIDER=sarvam\|murf`; new vendor: `build(settings) -> TTSSpec` + one translator in the platform adapter |
| STT | Sarvam (`hi-IN`); Deepgram also available | `app/providers/stt/` | `STT_PROVIDER=sarvam\|deepgram`; new vendor: same as TTS |
| LLM | Groq gpt-oss-120b, Gemini `gemini-3.1-flash-lite` as backup | `.env` only | Any OpenAI-compatible URL (Claude, OpenAI, local) |
| Business logic | — | `app/brain/` | Doesn't change when vendors do |

Providers describe *what* they want (vendor-neutral specs in `app/core/specs.py`);
the platform adapter decides *how* to wire it. That's why switching from
Deepgram + Murf to Sarvam was one new file plus two lines in `.env`, and
swapping Agora touches one file + the test page.

## Run it

**First time only**
1. Install `uv` (`curl -LsSf https://astral.sh/uv/install.sh | sh`) and ngrok
   (`brew install ngrok`, then `ngrok config add-authtoken <token>`).
2. **Accounts**: Agora project with Conversational AI enabled and an App Certificate
   (console.agora.io); Sarvam API key (dashboard.sarvam.ai), used for both STT and TTS;
   Groq key (console.groq.com). Optional: Gemini key (aistudio.google.com) for the backup LLM.
3. `cp .env.example .env` and fill it in. `PUBLIC_BASE_URL` is your ngrok address
   (a free static domain from the ngrok dashboard, e.g. `https://xyz.ngrok-free.dev`).
4. Voice: Sarvam's `ritu` is the default. To change it, set `SARVAM_TTS_SPEAKER`
   (bulbul:v3 voices are listed in `.env.example`; the older names in Agora's docs,
   like "anushka", no longer work). With Murf instead: `TTS_PROVIDER=murf` and
   `uv run python scripts/murf_voices.py` → set `MURF_VOICE_ID`.

**Every time**
```bash
./scripts/start.sh
```
It sets up the Python environment (`uv sync`, no manual venv needed), checks `.env`,
sends one tiny request to the main and backup LLMs, starts the ngrok tunnel,
starts the server, checks the brain is reachable through the tunnel, and prints
**Ready: open http://localhost:8000**. Ctrl+C stops everything, ngrok included.
`./scripts/start.sh --reload` also restarts the server on code changes (drops a call in progress).
Check the LLMs alone: `uv run python scripts/check_llms.py`.

Then open **http://localhost:8000**, click *Start call*, allow the mic, talk.
The console shows the conversation live, every tool the brain ran, today's
bookings and (in Debug mode) flags. Calls are saved; review one later at
http://localhost:8000/?call=<call id>. Bookings as JSON: http://localhost:8000/api/bookings.
The console only opens on localhost: through ngrok everything except /llm is blocked.

Tests (no keys needed): `uv run pytest`

## What to check on the first call
- Greeting plays in Hindi with the recording notice.
- "Kal Dr Sharma ke saath appointment chahiye" → agent checks slots, reads back, books.
- "Seene mein dard hai" → immediate 108 message (server log: `emergency guard triggered`).
- Server log `brain first token after N ms` → your LLM latency per turn.

## Known limits of this POC
- Agora keeps only user/assistant text in history; tool results aren't remembered
  across turns (fine for now; bookings are in the DB).
- `transfer_to_human` only logs. Real transfer comes with telephony (Agora SIP/PSTN).
- Browser only; a phone number is the next step.
