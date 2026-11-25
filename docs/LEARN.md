# Learn: voice AI basics

Short notes for learning voice AI while building the receptionist. New "#learn" topics get added here.

---

## How a voice AI call works

Every voice AI call is the same loop, repeated each turn:

```
Caller speaks
   │  audio (internet or phone line)
   ▼
1. Speech-to-text (STT)    audio → text      "Kal Dr Sharma ka appointment chahiye"
   ▼
2. Brain (LLM + tools)     text → reply      checks free slots, decides what to say
   ▼
3. Text-to-speech (TTS)    reply → voice
   ▼
Caller hears the answer … and the loop starts again
```

- **STT (speech-to-text):** turns the caller's voice into text.
- **LLM (the AI model):** reads the conversation and writes the reply.
- **Tools:** small pieces of our code the LLM can call, e.g. "check free slots", "book appointment".
- **TTS (text-to-speech):** turns the reply into a voice.

The hard parts:
- **Speed (latency):** each step adds delay; callers notice pauses longer than about a second. So every step *streams*: TTS starts speaking the first sentence while the LLM is still writing the rest.
- **Turn detection:** knowing when the caller has *finished* speaking (not just paused). Wait too long and it feels slow; too short and the agent cuts people off.
- **Barge-in:** if the caller interrupts, the agent must stop talking and listen.

---

## Who does what in our POC

| Step | Who does it |
|---|---|
| Carry the audio, detect when the caller stopped, handle interruptions | **Agora** (Conversational AI Engine) |
| Speech-to-text | **Deepgram**, run by Agora (or **Sarvam**, better for Hindi, with a key) |
| The brain: what to say, bookings, safety rules | **Our own code** (`app/brain/`) |
| The AI model inside the brain | **Groq** for now (swappable: Claude, OpenAI, …) |
| Text-to-speech | **Murf Falcon** |

**Key design choice: the brain is ours.** Agora handles the plumbing. Each time the caller finishes speaking, Agora sends the text to our server (`/llm/chat/completions`) and asks "what should I say?". Our server answers, and Agora has Murf speak it.

Because the clinic logic never lives inside Agora or Murf, either can be swapped later by changing one adapter file in `app/providers/`, without touching the brain.

---

## Which Agora option we use

Agora offers several ways to build a voice agent (a no-code agent builder in the console, client SDKs, and a server REST API). We use the **Conversational AI Engine through its REST API, with our own brain as the LLM**.

How a call starts:
1. Our server makes a channel (a private "room" for the call) and a token (a pass to enter it).
2. The caller joins the channel. For now that's the browser test page (`web/index.html`) using Agora's web audio SDK.
3. Our server asks Agora's cloud to send an AI agent into the same channel (`POST .../join`). Ending the call is `.../leave`.

The `/join` request tells Agora what to use for each step:
- **STT:** Deepgram (or Sarvam)
- **LLM:** "OpenAI-style", pointed at **our** `/llm/chat/completions`. Agora never runs its own model.
- **TTS:** Murf

**Not used yet:** Agora's phone-line support (SIP/PSTN) for real phone numbers. That comes later. Until then, "transfer to staff" only writes a log line.

Code: `app/providers/platforms/agora.py`

---

## ngrok and the brain key

Both exist for one reason: **Agora's cloud has to call code running on our laptop.**

```
Caller speaks → Agora cloud turns speech into text
             → Agora asks OUR BRAIN: "the caller said X, what do I reply?"
             → brain (app/main.py, on the laptop) answers
             → Agora has Murf speak it
```

**ngrok (`PUBLIC_BASE_URL`): a public address for the laptop.**
- The brain runs at `http://localhost:8000`. `localhost` means "this computer", so only our own Mac can reach it. Agora's cloud can't.
- ngrok gives the laptop a temporary public https address and tunnels everything sent to it into `localhost:8000`:
  `Agora cloud → https://abcd-1234.ngrok-free.app → (tunnel) → localhost:8000`
- When a call starts, our server tells Agora: "for each reply, call `PUBLIC_BASE_URL/llm/chat/completions`."
- Without it: the test page loads, but the bot never answers.
- After deploying to a real server (Railway, Fly.io…), the server has its own public address and ngrok isn't needed.

**Brain key (`BRAIN_API_KEY`): a password between our server and Agora.**
- The ngrok address is public. Anyone who finds it could call the brain, and each call spends our LLM credits.
- When a call starts, our server gives Agora the key. Agora sends it with every request (`Authorization: Bearer <key>`), and the brain rejects requests without it (`app/brain/router.py`).
- It's only ever typed into `.env`; the code hands it to Agora. So any long random value works: `openssl rand -hex 32`.
- Never leave it blank: an empty key turns the check off.

| | What it is | Why |
|---|---|---|
| ngrok / `PUBLIC_BASE_URL` | Public address that tunnels to the laptop | So Agora can reach the brain |
| `BRAIN_API_KEY` | Password only our server and Agora know | So nobody else can use that address |
