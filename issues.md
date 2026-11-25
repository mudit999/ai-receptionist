# Issues

Problems found while testing calls. Each one says what was seen, the likely cause, and an idea for a fix.

## Cancellation fails and falls back to "staff will call you" (found 20 Nov 2026)

**Seen:** the caller asked to cancel. The agent said it could not cancel, then said it had "communicated that to staff". Booking #1 (Dr. Sharma, 25 Nov, 11:00) was still `booked` in the database afterwards.

The handover itself is by design: when stuck, the agent calls `transfer_to_human`. The failed cancellation is the bug. The exact cause is not confirmed yet; check the uvicorn log for a `tool cancel_appointment(...)` line. If there is one, it shows the arguments used and the result. If there is none, the agent gave up before trying.

Potential bugs behind it:

1. **The phone number must match exactly.** `Store.cancel` ([app/brain/store.py](app/brain/store.py)) only cancels when `booking_id` and `patient_phone` both match the saved values character for character. A space, "+91", a dash, or a misheard digit makes it fail. The tool then returns `cancelled: False`, and the agent escalates.
2. **A misheard phone number is saved at booking time.** Booking #1 was stored with `65432112278`, which has 11 digits; Indian mobile numbers have 10. STT got the number wrong and nothing checked it.
3. **Cancelling needs a booking number the caller won't know.** `cancel_appointment` requires `booking_id`. Real patients won't remember it, and it isn't clear the agent even says it when confirming a booking.
4. **The agent forgets tool results between turns.** The brain keeps only user and assistant text (`_clean_history` in [app/brain/router.py](app/brain/router.py)), so within the same call the agent no longer knows the booking number it just created. This is also listed as a known limit in the README.
5. **The prompt has no cancellation steps.** `system_prompt` ([app/brain/prompts.py](app/brain/prompts.py)) covers booking but says nothing about how to cancel, so the model improvises.
6. **The handover is not real.** `transfer_to_human` only writes a log line, but the caller is told staff were notified. Fine while testing, but it promises something that doesn't happen.

**Fix ideas (not planned yet):**
- Find bookings by phone number alone, after normalising it (remove spaces, dashes and "+91").
- Read back the booking that was found before cancelling.
- Add cancellation steps to the prompt.
- At booking time, check the phone number has 10 digits and ask again if it doesn't.
- Say the booking number clearly when confirming a booking.

## Test call 20 Nov 2026 (call-48c788d96bcb): greeting, made-up phone number, rambling

Found by replaying the saved call in the console (`/?call=call-48c788d96bcb`).

1. **Greeting played twice, second one without the recording notice.** A noise cut the greeting after "namaste" (Agora interrupts after only 160 ms of sound). Agora then sent a blank caller turn, and the LLM invented its own greeting.
   - Fixed: blank caller turns are ignored and never reach the LLM.
   - Fixed: the greeting is shorter, with the recording notice straight after the hello.
   - Fixed: the agent can only be interrupted after 400 ms of speech (`barge_in_min_speech_ms`).
   - Watch: confirm the notice is heard in full on real calls.
2. **Booked a phone number the caller never said.** The caller said a garbled 12-digit number, and the LLM booked `9876543210` without reading it back (booking #3).
   - Fixed in code: `book_appointment` refuses numbers that aren't 10 digits, or whose digits the caller didn't say ([app/brain/phone.py](app/brain/phone.py)).
   - Fixed in the prompt: the agent must read back the phone number digit by digit.
   - Still open: booking #3 is in the database with the wrong number. Delete or cancel it by hand.
3. **Blank turns re-answered the previous sentence.** The brain looked for the last *non-empty* caller message, so on a blank turn it answered the caller's earlier sentence again.
   - Fixed: the raw last message is checked instead.
4. **Several replies glued together with "…".** It couldn't be reproduced: the same conversation sent cleanly gave one short reply each time.
   - Fixed (safety net): spoken replies stop after 3 sentences, and the console flags it.
   - Fixed: the prompt says to speak only its own turn.
   - Open: each turn now saves what Agora sent (`request` events in `call_events`). Check those next time it happens.
5. **Asked for name, phone, doctor and day all at once.** The prompt told it to.
   - Fixed: the prompt now asks one thing per turn: doctor → day → time → name → phone.
6. **Sentences split in half.** Agora ended the caller's turn after 640 ms of silence, so a pause mid-sentence sent half, then the whole sentence again.
   - Fixed: it now waits 1000 ms (`end_of_speech_silence_ms`).
   - Watch: if replies now feel slow to start, try 800 ms.
7. **Cancellation compared phone numbers exactly** (see the first issue above).
   - Partly fixed: both sides are now cleaned to 10 digits before comparing. Finding a booking without its booking number is still open.

## Test call 20 Nov 2026 (call-06b84a9069b8): booked twice on "thank you", rambling, numbers

What worked: the greeting played once, the agent asked one thing at a time, caught a 9-digit number, read the phone back, and invented nothing.

1. **Booked twice.** After booking #4, "धन्यवाद" made the LLM call `book_appointment` again. The tool said "slot taken" (by #4 itself), so the agent offered other times and booked #5.
   - Fixed in code: one active booking per phone, doctor and day. A repeat returns `already_booked` with the existing booking.
   - Fixed: the brain now remembers tool results. Each turn adds a "done so far in this call" note to the system prompt ([app/brain/memory.py](app/brain/memory.py)).
   - Fixed in the prompt: "thank you" after a booking means goodbye, and only a yes to the read-back confirms.
2. **Several answers in one reply** (confirmed by replaying the exact messages Agora sent, 4 out of 4 runs). `gpt-oss-120b` answers, goes back to reasoning, then answers again, up to 17 bursts.
   - Fixed: only the first burst is spoken ([app/brain/llm.py](app/brain/llm.py)).
   - Fixed: if the agent already asked a question and also called a tool, nothing more is spoken that turn.
   - Fixed: my 3-sentence cap no longer flags replies that simply end at sentence 3.
3. **25 s of silence.** Groq's free-tier rate limit (429) plus quiet SDK retries; reproduced during testing (8.6 s and 18.5 s starts, one 429).
   - Fixed: no hidden retries, and an 8 s limit. The caller hears the failure message instead of silence, and the console flags "rate limit" or "too slow".
   - Open: the rate limit itself. Upgrade the Groq tier, shorten the prompt and history, or compare other models with scenario tests.
4. **Numbers.** STT writes spoken numbers as words and often glues them ("eightseven"). The LLM miscounted them.
   - Fixed: the brain adds exact digits for the LLM, e.g. `[digits heard: 987654321, 9 digits]`.
   - Fixed: the console shows digits; hover to see the original words.
   - Deepgram's `numerals` option doesn't support Hindi, so it can't do this for us.
5. **Re-checked availability every turn.** Fixed by the memory note and the prompt.
6. **Minor, open:** the name was spelled two ways ("Bidoali" / "Bidoli"); the memory note should keep it consistent within a call.

Also added: an appointment card per booking (doctor, specialty, time, patient, phone, fee) and a fee for each doctor in `clinic.py`. Test bookings #4 and #5 were cancelled.

## Test call 20 Nov 2026 (call-392d8abb2ddd): phone number took 6 tries, "say only yes"

Booked #6 (Mohit Singla, 21 Nov 10:30), but the phone number took 6 attempts, mostly because of our bug.

1. **English digits written in Hindi letters.** STT runs in Hindi mode, so spoken English digits often came out as "वन टू", glued with Latin ("वनeight", "threefourfive…"). Our parser didn't know these, so two correct 10-digit numbers were treated as incomplete, and one the caller confirmed was **refused by the booking tool**.
   - Fixed: वन, टू, थ्री, फोर, फाइव, सिक्स, सेवन, एट and नाइन are recognised.
   - Fixed: mixed-script words are split.
   - Fixed: the LLM note and the screen count digits, not words.
   - Fixed: the special hyphens in read-backs ("एक‑दो‑तीन") are handled.
2. **The agent didn't say what it heard**, only "say it again".
   - Fixed in the prompt: it says how many digits and which ones it heard.
3. **"कृपया केवल हाँ कहिए" ("please only say yes")** at the read-back.
   - Fixed in the prompt: the read-back now ends with "क्या सब सही है, या कुछ बदलना है?".
   - Added: a change flow (update one detail, re-check, read back again).
   - Added: "anything else?" before goodbye.
4. **The screen showed times and dates as words.**
   - Fixed: Hindi times and dates show as digits ("10:15 AM", "21 November 2026"), and 2 or more offered times show as a list ([app/brain/spoken_times.py](app/brain/spoken_times.py)).
5. **Open, to try:** Deepgram `language=multi` (Hindi + English). It might write English digits as Latin and handle Hinglish better. Untested.
6. **Open:** "Reply shortened" appears often. The extra answers are being dropped, but the model still produces them, so it's worth tracking how often.

## Test call 20 Nov 2026 (call-8cdcceb56d3e): doctors without specialty, invented times, rate limit ended the call

1. **Doctors listed without their specialty**, so the caller couldn't choose.
   - Fixed: each doctor has a Hindi specialty (`speciality_hi` in `clinic.py`), and the prompt says to always mention it.
2. **Wrong and invented times.** The tool returned 10:00, 10:15, 10:45 … 17:00; the agent said "दस बजे पंद्रह मिनट" and "2 PM to 4:45 PM" (the clinic is closed then).
   - Cause: the LLM converted times to Hindi words itself, and it only saw the first 12 slots.
   - Fixed: **the LLM now writes every number as digits**, and our code turns them into spoken Hindi for the voice ([app/brain/speech.py](app/brain/speech.py)): times, ranges, phone numbers digit by digit, dates, fees and plain numbers. Numbers split across streamed pieces are held back until complete.
   - Fixed: `check_availability` returns 3 `suggest` times (nearest to a `preferred` morning, evening or HH:MM) plus a day `summary`. The prompt says to offer exactly those.
   - Fixed: the screen shows the LLM's digits, with 24-hour times shown as AM/PM.
3. **The call ended on a Groq rate limit** (429: 8000 tokens per minute on the free tier; each turn used about 3,100 tokens).
   - Fixed: one retry when Groq asks to wait 4 s or less.
   - Fixed: the prompt is shorter and the LLM gets only the last 12 messages. Simple turns now use about 1,300 tokens.
   - Fixed: the console shows tokens per turn and flags retries and large turns.
   - Open: real clinics will need a paid tier or another provider.
4. **Open:** "Reply shortened" is still common; the extra answers are dropped, but the model keeps producing them.

## Test call 20 Nov 2026 (call-0a513e3fb6f8): first clean booking; small speech and flow fixes

Booked #7 in about 2 minutes. The doctors' specialties, phone number on the first try, read-back with "कुछ बदलना है?", "anything else?" and goodbye all worked, with no rate-limit errors.

1. **"सुबह सुबह दस बजे बजे".** The LLM wrote "सुबह 10:00 बजे", and the speech converter added "सुबह" and "बजे" again.
   - Fixed: the converter absorbs a part-of-day word before a time and "बजे" after it, and uses the part of day to read 12-hour times ("शाम 5:00" is 5 PM).
   - Fixed: the prompt says to write bare HH:MM.
2. **The same question twice in one reply.** While asking for the phone number, the model also called `check_availability`, then spoke again after it.
   - Fixed: after an availability check, nothing more is spoken in that turn. Only booking, cancel and handover results get a follow-up sentence.
3. **A clumsy time step.** It asked an open question with made-up examples instead of offering the suggestions, then offered 3 options after the caller had already said "दस बजे".
   - Fixed in the prompt: accept a free time the caller names, otherwise offer the `suggest` times at once, never give example times or dates, and don't check availability while collecting name or phone.
4. **The name was saved in Devanagari** ("मोहित संगला").
   - Fixed: booking cards also show it in Latin letters ("Mohit Sangla").
   - Open: STT heard "Singla" as "संगला"; a spelling check by the agent isn't done yet.

## 20 Nov 2026, late: silent calls (ngrok down), then Deepgram `language=multi`

1. **Three silent calls** (call-54f7ffa06ea5, call-3be26f1dcb87, call-1f190cef4338): the greeting played, then nothing. Cause: **ngrok wasn't running**, so Agora couldn't reach `/llm`. It wasn't Deepgram or the language setting.
   - Fix: restart ngrok with the same dev domain.
   - Planned: a pre-flight check (see features.md).
2. **`language=multi` is unsuitable for Hindi callers** (call-37a2b60c5c40). Deepgram guessed the wrong language: "Doktor annem dışarı mı?" (Turkish), "ده حسابم ابر" (Persian), "ಅಪಾಯಿಂಟ್ ಮೆಂಟ್" (Kannada).
   - Decision: use `STT_LANGUAGE=hi`.
   - Fixed (safety net): transcripts that are mostly in another script get "please repeat" without an LLM call (flagged in the console), and a few stray foreign words are dropped ([app/brain/transcript.py](app/brain/transcript.py)).
3. **Invented example dates.** The model suggested "22 November", a Sunday, despite the "no examples" rule.
   - Fixed: the prompt now lists the real next open days, and the model may only suggest from those.
4. **"बाईस (22)" was spoken as "बाईस (बाईस)".**
   - Fixed: the speech converter drops a bracketed number that repeats the one before it, and the prompt says to write each number once.
5. **Open:** "शिमला," appeared at the start of a reply, apparently model nonsense with nothing in the input to explain it. Watch for it.
6. **Open:** Deepgram now runs on our own key. Usage and errors are visible in the Deepgram console.

## 21 Nov 2026: invented details, early booking, rate-limit failures (Sarvam call call-bdef962938b5 and call-8233826a3a2a)

1. **The model tried to book before asking for name and phone, inventing them** ("राहुल शर्मा", "98765 43210"; earlier "9876543210"). Only the phone check stopped it.
   - Fixed in code ([app/brain/tools.py](app/brain/tools.py)): `book_appointment` refuses unless the caller said the name (both scripts, small spelling differences allowed), said the 10-digit phone, the agent's previous turn read back the phone and time, and the caller answered without asking for a change. Each refusal names the one next step.
   - Fixed: after a refused booking nothing more is said that turn (no doubled "नाम बताइए").
2. **The double-booking guard matched another patient** (Rohit's booking for Mohit, same test phone).
   - Fixed: a repeat only if the same phone, doctor and day *and* the same time or the same person (strict name match: Rohit ≠ Mohit).
3. **Groq's free rate limit ended calls.**
   - Fixed: a backup LLM (any OpenAI-compatible API; Gemini via Google AI Studio by default). It answers whenever Groq fails before speaking, so the caller doesn't hear the failure message. Free tiers: test data only.
   - Six doctors made each request ~2,100–2,600 tokens, so the clinic is back to the 2 original doctors (per-doctor schedules stay, for adding doctors later).
4. **"bone specialist" was transferred to staff.** Fixed in the prompt: if the clinic has no such doctor, say so and offer the general physician. Each doctor can now have their own days and hours (4 extra doctors were tried, then removed to keep requests small).
5. **"मैं समझता/समझती हूँ".** Fixed: the receptionist is female in the prompt.
6. **Smaller:** "सब सही है" counts as yes; at most 3 days offered (per doctor); no availability check before the caller picks a day; "10:00 पर" spoken as "दस बजे".

## 21 Nov 2026 (call-a39cbf8c120c): Sarvam voice was silent
- STT and the brain worked, but nothing was heard. Sarvam rejected every sentence: speaker "anushka" (from Agora's Sarvam page) doesn't exist on `bulbul:v3`, and `bulbul:v2` is retired. Agora passes no TTS errors to us, so the call was just silent.
- Fixed: default voice `ritu`; the adapter checks the voice name before a call starts, so a wrong name now shows an error in the console. Samples in `voice-samples/` (git-ignored).

## 21 Nov 2026 (call-0598cf93cae3): unavailable doctor pushed twice
- The caller asked twice for a bones doctor; the agent offered the general physician both times, then took "ठीक है" as a yes and started booking him.
- Fixed in the prompt: say once that we don't have that doctor (may mention the general physician once); if the caller insists, say "…उपलब्ध नहीं हैं" and offer other help; never book another doctor unless clearly asked; no transfer. Checked live: asked twice → "not available", "ठीक है" → goodbye, no booking.
- Open: the model once wrote "डॉ. प्रिया मेहा" (Mehta). Watch for it.
- Open: it checked availability before the caller picked a day (23 Nov on its own). Could be enforced in code if it repeats.
