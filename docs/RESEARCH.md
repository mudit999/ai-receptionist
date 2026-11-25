# AI Receptionist: notes from round 1

> **Reference, not rules.** These are ideas, research and lessons from the first attempt (14–20 Nov 2026).
> Use them when relevant, question them freely, and replace anything the POC proves wrong.
> Facts about libraries and prices were checked on the dates given and may be out of date.
>
> Round-1 code was scratched on 20 Nov 2026 (backup: `~/.Trash/receptionist-scratched-20261120-122444`).
> Visual version of these notes: https://claude.ai/artifact/TLtdxY1McCyboEZageeLZK

---

## 1. Original MVP idea
- One clinic, 1–2 doctors, fixed time slots; inbound calls only; Hindi, English, Hinglish.
- Features considered:
  1. Answer calls 24/7 with a natural voice
  2. Book / reschedule / cancel against real availability
  3. FAQs (timings, fees, address, which doctor for what)
  4. WhatsApp confirmation on booking + reminder the evening before (reply to confirm/cancel)
  5. Hand off to a human when unsure, when asked, or on urgent keywords
  6. Web dashboard: today's bookings, call transcripts, missed-call summaries
- Left out: payments, EMR integration, multi-branch, other regional languages, outbound calling.

## 2. Architecture idea
```
Caller → Telephony (Exotel / Plivo / Twilio number)
       → streaming audio → STT → LLM agent with tools → TTS → audio back to caller
Backend: Python (FastAPI) + Postgres
Voice orchestration: Pipecat (LiveKit Agents was the alternative)
WhatsApp: Meta Cloud API (or Gupshup)
Dashboard: Next.js
```
- **Single agent with tools** was preferred over multi-agent, because every extra LLM hop is an audible pause.
- Tool ideas: `check_availability(doctor, date)`, `book_slot(patient_name, phone, doctor, slot)`, `cancel_or_reschedule(booking_id, new_slot?)`, `get_clinic_info(topic)`, `transfer_to_human(reason)`.
- Tools as plain in-process Python functions; **MCP not needed** (it would add a hop per tool call).
- Later idea: a post-call agent that summarises and tags transcripts after the call ends.
- Engineering ideas: stream every stage (target < ~1 s response), support barge-in, prevent double-booking with a DB constraint + transaction, reject past dates, respect clinic hours, test booking logic, log every call (timestamps, transcript, tool calls, outcome, latency per stage).

## 3. What round 1 built
A browser voice bot at `http://localhost:7860`: Hindi greeting with recording notice, replies in the caller's language, FAQs from demo data ("Sharma Family Clinic", Jaipur, 2 doctors, ₹500 fee), barge-in, refused medical advice, sent emergencies to 108. **Never run with real API keys.** Files: `app/bot.py` (pipeline), `app/providers.py` (free/paid switch from `.env`), `app/prompts.py` (clinic facts, greeting, system prompt), `.env.example`, `docs/ACCOUNTS_CHECKLIST.md`.

Pipeline:
```
transport.input() → STT → user aggregator (VAD turn detection) → LLM → TTS → transport.output() → assistant aggregator
```

## 4. Pipecat 1.16 facts (verified against installed source, 14 Nov 2026)
- Python **3.12** (3.15 too new for some voice deps), managed with `uv`. Package: `pipecat-ai[groq,kokoro,anthropic,sarvam,webrtc,silero,runner]==1.16.0`.
- **Runner**: bot exposes `async def bot(runner_args)` and calls `pipecat.runner.run.main()`. FastAPI server on port 7860 with a prebuilt browser UI at `/client`, plus Exotel/Plivo/Twilio/Telnyx websockets. Browser test = same bot as phone bot; only the transport differs.
- `create_transport(runner_args, transport_params)` with `{"webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True), "exotel": lambda: FastAPIWebsocketParams(...), ...}`.
- Services take `settings=Service.Settings(...)`; `params=InputParams(...)` and `model=` are deprecated.
- `LLMContext()` + `LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=0.6))))`. VAD lives on the user aggregator.
- Greeting: `task.queue_frames([TTSSpeakFrame(GREETING)])` in `on_client_connected`; skips the LLM, appended to context by default.
- `PipelineParams(enable_metrics=True, enable_usage_metrics=True)` logs per-stage TTFB.
- Anthropic service: with no thinking/effort set, Pipecat sends each model's lowest setting (e.g. `effort: low` for `claude-opus-5-5`). `enable_prompt_caching=True` caches the system prompt.
- No built-in Murf or Agora service in 1.16.

## 5. Providers
| Stage | Option | Notes |
|---|---|---|
| STT | Groq Whisper `whisper-large-v3-turbo` (free) | Segmented, not live. Force `language=HI`; auto-detect mislabels short Hinglish (e.g. Urdu). A mixed Devanagari+English `prompt` keeps English words in Latin. |
| STT | Sarvam `saaras:v4` (paid credits) | Streaming, Indian languages; `mode="codemix"` for Hinglish. |
| LLM | Groq `openai/gpt-oss-120b` (free) | Reasoning model; `reasoning_effort="low"` for voice. |
| LLM | Claude `claude-opus-5-5` / `claude-haiku-5-5` (paid) | Compare on real timings. |
| TTS | Kokoro (free, local) | No key; ~300 MB first-run download. Hindi voices `hf_alpha`, `hf_beta`, `hm_omega`, `hm_psi`. |
| TTS | Sarvam Bulbul v3 (paid credits) | Devanagari → Hindi, Latin → Indian English; one voice for all three. Voices: priya, neha, ritu, simran, kavya, shubh, aditya, rahul… |
| TTS | Murf Falcon 2.1 (free credit) | See §7. Needs a custom Pipecat service. |

Free stack needs one key (`GROQ_API_KEY`). Groq free tier: roughly 30 requests/min, 1,000 LLM requests/day; each caller turn = 1 STT + 1 LLM request. Fine for development, not for a live clinic. Idea: make each stage switchable from `.env` (`STT_PROVIDER`, `LLM_PROVIDER`, `TTS_PROVIDER`) through one `providers.py`.

**Prompt trick:** ask the LLM to write Hindi in Devanagari and English in Latin script, and numbers/times as words ("शाम पाँच बजे"), so TTS pronounces each correctly. No markdown/emoji; 1–2 short sentences per turn.

**Latency budget (targets, not measured):** silence 600 ms (`stop_secs`) + STT ~150 ms + LLM first sentence ~450 ms + TTS ~200 ms. The silence wait is the biggest knob.

## 6. Design reasoning
- **One agent with tools:** one model call per reply keeps pauses short.
- **Stream every stage:** TTS starts on the first sentence while the LLM is still writing.
- **Greeting bypasses the LLM:** plays instantly and always includes the recording notice.
- **Barge-in:** VAD hears the caller → an interruption flushes queued LLM/TTS output; context keeps only the words actually spoken.
- **One bot for browser and phone:** only the transport differs.
- **Swappable providers:** change STT/LLM/TTS from `.env` without code changes.
- **Function tools, not MCP:** no extra hop per tool call.
- **Pipecat over Agora:** full control over each stage.

## 7. Researched services (20 Nov 2026)
- **Murf.ai: worth testing as TTS.** $10 free API credit, no card, 5 concurrent requests. Falcon 2.1: Hindi + Indian English, one voice switches languages, claims <100 ms to first audio, $0.01 / 1,000 chars (≈1,000 min of speech for $10, rough estimate). STT beta "Finch-Indic" $0.12/hr. Startup programme: 50M chars free for 3 months. Needs a custom Pipecat service (~½–1 day).
- **Agora: skip for the build.** Conversational AI Engine: 300 free min, then $0.10/min, bundles STT+LLM+TTS and SIP/PSTN. Replaces Pipecat, leaving less control over each stage; custom models need sales; unclear on +91 numbers. Worth revisiting if speed to launch matters more than control.
- **MCP:** not needed in the product; optional during development (e.g. a Postgres MCP).

## 8. Accounts & approvals
- **Telephony + KYC** (start early, takes days): Exotel or Plivo for +91 (PAN, address proof, business proof; ~2–5 working days). Demo fallback: Twilio trial number.
- **Meta WhatsApp Cloud API**: free test number messages up to 5 verified recipients without business verification. Templates need approval; drafts (English + Hindi, Utility):
  - `appointment_confirmation`: "Namaste {{1}}, your appointment with {{2}} is confirmed for {{3}} at {{4}}. Reply 1 to confirm, 2 to cancel."
  - `appointment_reminder`: "Reminder: {{1}}, you have an appointment with {{2}} tomorrow at {{3}}. Reply 1 to confirm, 2 to cancel."
- Instant/free: Groq, ngrok. Optional/paid: Sarvam, Anthropic, Murf, Deepgram, ElevenLabs, Cartesia.

## 9. Draft 2-week plan (full-time)
Cuts considered: real-clinic pilot (demo instead), tuning on clinic recordings (~30 scripted phrases instead), the differentiator.

| Day | Goal | Done when |
|---|---|---|
| 1 | Keys, first browser conversation; start KYC, Twilio trial, Meta app + templates; commit | 2-min Hinglish conversation works |
| 2 | Phone number answers via ngrok; baseline latency | Call from mobile answered |
| 3–4 | Postgres schema + booking logic + tests | `pytest` green |
| 5–6 | Tools wired in; read-back; transfer; keyword emergency guard | Voice booking lands in DB |
| 7 | Buffer: 20 scripted test calls | Works in all 3 languages |
| 8 | WhatsApp confirmation | Message arrives |
| 9 | Evening-before reminder + reply 1/2 | "2" cancels |
| 10 | Call logging | Every call in DB |
| 11–12 | Dashboard | Browsable |
| 13 | Test pass + deploy (Railway/Fly.io) | Works with laptop off |
| 14 | Demo video, README with measured latency, show clinics | Shareable |

Day 7 as the real deadline for voice booking; deploy on Day 13, not 14.

## 10. Lessons
- Commit a baseline before branching or experimenting (round 1 had zero commits).
- For a POC next to existing work, a git worktree on its own branch beats a plain copy, unless the POC is throwaway.
- Don't let two sessions write in one folder; give each writer its own worktree.
- Get one real end-to-end run working before building more.
- External approvals (KYC, WhatsApp) are the bottleneck; start them first.
- Pipecat changes fast: verify APIs in the installed source instead of relying on memory.

## 11. Possible differentiators
A specialty (dental / physio / IVF / veterinary), a deeper regional language, outbound follow-ups for patients who didn't return, or transcript analytics for the doctor.
