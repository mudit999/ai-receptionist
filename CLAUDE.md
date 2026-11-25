# AI Receptionist

## What this is
An AI voice agent that answers phone calls, answers common questions and books appointments.

**Current focus:** small clinics in India (one or two doctors, one person handling every call), with callers speaking Hindi, English and Hinglish. This is where we start, not the limit of the project: other kinds of businesses, languages or regions may follow.

## Stage: starting point
- We are at the beginning. This may stay small or grow into a larger product, so build in a way that doesn't block either.
- Architecture, tools, providers and scope are **open**. Propose options, question earlier choices, and say when something here or in `docs/RESEARCH.md` looks wrong.
- `docs/RESEARCH.md` holds findings from a first attempt (research, library facts, a draft plan, lessons). Read it when relevant. Treat it as background, not as decisions.
- When a choice is settled, it can be added to this file.

## Settled (20 Nov 2026)
- POC uses **Agora Conversational AI** (voice platform: audio, STT, TTS orchestration) and **Murf Falcon** (TTS). This replaces the "skip Agora" note in `docs/RESEARCH.md`.
- Both must stay **swappable**: vendor-neutral specs (`app/core/specs.py`) + one `VoicePlatform` port (`app/core/ports.py`); each vendor lives in one adapter file under `app/providers/`, chosen from `.env`.
- Prompt, tools, bookings and safety rules live in **our own brain**: an OpenAI-compatible `POST /llm/chat/completions` (SSE) that the platform calls. The LLM behind it is any OpenAI-compatible API.
- Stack: Python + FastAPI + SQLite (POC), managed with `uv`.

## Safety for clinic calls (fixed, even during experiments)
These protect patients whenever the agent serves a clinic:
- Never give medical advice, a diagnosis, or medication guidance.
- On emergency signs (chest pain, breathing trouble, unconsciousness, heavy bleeding, or the Hindi equivalents), tell the caller to dial **108** immediately and offer to connect clinic staff.
- Read back name, date, time and doctor before confirming any booking.
- Announce at the start of every call that it may be recorded or transcribed (DPDP Act), and store only what is needed.

## Basics
- Secrets only in `.env`, never in code or commits. Keep an `.env.example`.
- Commit a working baseline before experimenting or branching.

## Working style
- **Plan first, then wait for approval.** For any task that builds or changes code, files or setup, first share the plan (what will be built, the approach and the key choices), then stop. Start executing only after the user says go. This applies even to small work. Research and reading docs to make the plan is fine without asking.
- Explain non-obvious code and design decisions as you go.
- Build one piece at a time.
- After each step, say how to run and test it.
