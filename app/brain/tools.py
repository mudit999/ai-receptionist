"""Tools the LLM can call. Plain Python functions; no MCP hop."""
from __future__ import annotations

import difflib
import json
import re
import logging
from datetime import date, datetime

from app.brain.clinic import (DOCTORS, MAX_BOOKINGS_PER_PHONE_PER_DAY, MAX_DAYS_AHEAD, SESSIONS,
                              schedule_text)
from app.brain.hinglish import to_hinglish
from app.brain.phone import normalise, spoken_digits, was_said
from app.brain.store import TZ, SlotTaken, Store

log = logging.getLogger("tools")

SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "check_availability",
            "description": "Free appointment times for a doctor on a date: a day summary and 3 times to offer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_id": {"type": "string", "enum": list(DOCTORS)},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "preferred": {"type": "string",
                                  "description": "Caller's preference if they gave one: 'morning', 'evening' or a time HH:MM"},
                },
                "required": ["doctor_id", "date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_appointment",
            "description": ("Book a slot. All details are mandatory and must come from the caller: never "
                            "invent or guess a name or phone number. Call only after you read back name, "
                            "doctor, date, time and phone, and the caller said yes."),
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_id": {"type": "string", "enum": list(DOCTORS)},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "time": {"type": "string", "description": "HH:MM, 24-hour"},
                    "patient_name": {"type": "string"},
                    "patient_phone": {"type": "string"},
                },
                "required": ["doctor_id", "date", "time", "patient_name", "patient_phone"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_appointment",
            "description": "Cancel a booking by its booking number and the phone number used.",
            "parameters": {
                "type": "object",
                "properties": {
                    "booking_id": {"type": "integer"},
                    "patient_phone": {"type": "string"},
                },
                "required": ["booking_id", "patient_phone"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "transfer_to_human",
            "description": "Hand the call to clinic staff (caller asked, or you are unsure).",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": ["reason"],
            },
        },
    },
]


class Tools:
    def __init__(self, store: Store):
        self.store = store

    def run(self, name: str, raw_args: str, caller_text: str = "",
            conversation: list[dict] | None = None) -> str:
        """Always returns a JSON string; errors go back to the LLM so it can recover.

        caller_text: everything the caller said this call. conversation: the
        caller/agent turns in order. book_appointment uses both to check the LLM
        isn't inventing details or skipping the read-back."""
        try:
            args = json.loads(raw_args or "{}")
            fn = getattr(self, f"_{name}")
            result = (fn(**args, caller_text=caller_text, conversation=conversation)
                      if name == "book_appointment" else fn(**args))
        except AttributeError:
            result = {"error": f"unknown tool {name}"}
        except (ValueError, TypeError) as e:
            result = {"error": str(e)}
        log.info("tool %s(%s) -> %s", name, raw_args, result)
        return json.dumps(result, ensure_ascii=False)

    def _check_availability(self, doctor_id: str, date: str, preferred: str | None = None):  # noqa: A002
        # The LLM offers exactly "suggest" (3 times picked here) instead of
        # working out times itself: it once offered "2 PM to 4:45 PM" while the
        # clinic is closed then. "summary" covers the whole day, so evening
        # slots are never cut off from a long list.
        day = _parse_date(date)
        if doctor_id not in DOCTORS:
            return {"error": f"unknown doctor; choose one of {', '.join(DOCTORS)}"}
        if (day - datetime.now(TZ).date()).days > MAX_DAYS_AHEAD:
            # Guardrail: no far-future bookings (also enforced in Store.book).
            return {"error": f"bookings open only up to {MAX_DAYS_AHEAD} days ahead; ask for a nearer day",
                    "suggest": []}
        slots = [s.strftime("%H:%M") for s in self.store.free_slots(doctor_id, day)]
        return {
            "doctor": DOCTORS[doctor_id]["name"],
            "date": day.isoformat(),
            "weekday": day.strftime("%A"),
            "summary": _summary(slots) or "no free times",
            "suggest": _suggest(slots, preferred),
            "works": schedule_text(doctor_id),
            "note": (f"{DOCTORS[doctor_id]['name']} does not work on {day:%A}"
                     if not self.store.all_slots(day, doctor_id) else None),
        }

    def _book_appointment(self, doctor_id, date, time, patient_name, patient_phone,  # noqa: A002
                          caller_text=None, conversation=None):
        # Every detail is mandatory and enforced here, in code: the model has
        # invented "राहुल शर्मा" / "98765 43210" and tried to book before asking
        # (test calls on 20 and 21 Nov). Each refusal names the ONE next step,
        # so the model asks for exactly that.
        if not str(patient_name or "").strip():
            return _not_yet("ask the patient's name")
        phone = normalise(patient_phone)
        if caller_text is not None and not name_was_said(patient_name, caller_text):
            return _not_yet(f"the caller has not said the name \"{patient_name}\". Never invent a name: "
                            "ask the patient's name")
        if len(phone) != 10:
            return _not_yet(f"the phone number must have 10 digits, got {len(phone)}. "
                            "Ask the caller to say it again, one digit at a time")
        if caller_text is not None and not was_said(phone, caller_text):
            return _not_yet("the caller has not said this phone number. Never guess or fill in a number: "
                            "ask the caller for their phone number")
        slot = datetime.fromisoformat(f"{date}T{time}").replace(tzinfo=TZ)
        # Duplicate guard: in a test call the agent re-booked when the caller
        # said "thank you", then booked a second slot. One active booking per
        # caller, doctor and day; repeating the request returns the existing one.
        # Only a repeat if it is the same person or the same time: one phone can
        # book for two family members (and a test phone was reused, 21 Nov).
        if doctor_id in DOCTORS:
            for existing in self.store.active_bookings(phone, doctor_id, slot.date()):
                same_time = existing["slot_start"] == slot.isoformat()
                if same_time or name_was_said(existing["patient_name"], patient_name, min_ratio=0.9):
                    return _already_booked(existing)
        # Checked after the duplicate guard: a repeated request for an existing
        # booking gets "already booked", not "read back first".
        if conversation is not None:
            problem = _readback_problem(conversation, phone, time)
            if problem:
                return _not_yet(problem)
        # Guardrail: a daily limit per phone stops prank/spam bookings.
        if self.store.bookings_made_today(phone) >= MAX_BOOKINGS_PER_PHONE_PER_DAY:
            return {"booked": False,
                    "error": (f"This phone number already made {MAX_BOOKINGS_PER_PHONE_PER_DAY} bookings today, "
                              "the daily limit. Do not book. Tell the caller politely and offer to connect clinic staff.")}
        try:
            booking_id = self.store.book(doctor_id, slot, patient_name, phone)
        except SlotTaken:
            return {"error": "slot already taken by another patient; check availability again"}
        return {
            "booked": True,
            "booking_id": booking_id,
            "doctor": DOCTORS[doctor_id]["name"],
            "speciality": DOCTORS[doctor_id]["speciality"],
            "when": slot.strftime("%A %d %B %Y, %H:%M"),
            "fee_inr": DOCTORS[doctor_id]["fee_inr"],
        }

    def _cancel_appointment(self, booking_id, patient_phone):
        return {"cancelled": self.store.cancel(int(booking_id), normalise(patient_phone))}

    def _transfer_to_human(self, reason):
        # POC: logged only. With telephony, this becomes a SIP transfer via the platform.
        return {"status": "staff notified; tell caller someone will call back shortly", "reason": reason}


def _sessions(times: list[str]) -> list[list[str]]:
    """Group free times into the clinic's sessions (morning, evening)."""
    groups = []
    for start, end in SESSIONS:
        g = [t for t in times if start.strftime("%H:%M") <= t < end.strftime("%H:%M")]
        if g:
            groups.append(g)
    return groups


def _summary(times: list[str]) -> str:
    """"morning 10:00-12:45 (11 free); evening 17:00-19:45 (12 free)"."""
    parts = []
    for g in _sessions(times):
        name = "morning" if g[0] < "12:00" else "evening" if g[0] >= "16:00" else "afternoon"
        parts.append(f"{name} {g[0]}–{g[-1]} ({len(g)} free)")
    return "; ".join(parts)


def _suggest(times: list[str], preferred: str | None, n: int = 3) -> list[str]:
    """Up to 3 times to offer: nearest to a preferred time, the first ones in a
    preferred part of the day, or by default the first of each session."""
    if not times:
        return []
    pref = (preferred or "").strip().lower()
    if re.fullmatch(r"\d{1,2}:\d{2}", pref):
        mins = lambda t: int(t[:2]) * 60 + int(t[3:])
        target = int(pref.split(":")[0]) * 60 + int(pref.split(":")[1])
        return sorted(sorted(times, key=lambda t: abs(mins(t) - target))[:n])
    if pref in ("morning", "सुबह", "subah"):
        picked = [t for t in times if t < "12:00"][:n]
        return picked or times[:n]
    if pref in ("evening", "शाम", "shaam", "night", "रात"):
        picked = [t for t in times if t >= "16:00"][:n]
        return picked or times[:n]
    if pref in ("afternoon", "दोपहर", "dopahar"):
        picked = [t for t in times if "12:00" <= t < "16:00"][:n]
        return picked or times[:n]
    groups = _sessions(times)
    picked = [g[0] for g in groups][:n]
    for t in times:
        if len(picked) >= n:
            break
        if t not in picked:
            picked.append(t)
    return sorted(picked)


def _not_yet(step: str) -> dict:
    return {"error": f"Not booked yet: {step}. Ask only for this, then continue.", "booked": False}


def _words(text: str) -> list[str]:
    """Latin-letter words of a text, with Devanagari converted (रोहित -> rohit)."""
    return re.findall(r"[a-z]+", to_hinglish(text).lower())


def name_was_said(name: str, caller_text: str, min_ratio: float = 0.8) -> bool:
    """True if at least one word of the name (3+ letters) was said by the caller,
    in either script and allowing small spelling differences (Singla/Singhla).
    For "is this the same person?" use a stricter ratio: Rohit/Mohit are 0.8."""
    heard = set(_words(caller_text))
    for w in _words(name):
        if len(w) >= 3 and any(difflib.SequenceMatcher(None, w, h).ratio() >= min_ratio for h in heard):
            return True
    return False


_CHANGE = re.compile(r"बदल|गलत|ग़लत|change|wrong|galat|badal", re.IGNORECASE)


def _readback_problem(conversation: list[dict], phone: str, time: str) -> str | None:
    """None if the agent's last turn read the details back and the caller has
    answered it without asking for a change; otherwise the next step to take."""
    turns = [m for m in conversation if m.get("role") in ("user", "assistant") and m.get("content")]
    if not turns or turns[-1]["role"] != "user":
        return "read back the details and wait for the caller's answer"
    agent = next((m["content"] for m in reversed(turns[:-1]) if m["role"] == "assistant"), "")
    hh, mm = time.split(":")[:2] if ":" in time else (time, "00")
    time_forms = {f"{int(hh)}:{mm}", f"{int(hh):02d}:{mm}", f"{int(hh) % 12 or 12}:{mm}"}
    if phone not in spoken_digits(agent) or not any(t in agent for t in time_forms):
        return ("read back name, doctor, date, time and phone number, then ask "
                "\"क्या सब सही है, या कुछ बदलना है?\"")
    if _CHANGE.search(turns[-1]["content"]):
        return "the caller wants to change something: ask what to change"
    return None


def _already_booked(row) -> dict:
    when = datetime.fromisoformat(row["slot_start"])
    doctor = DOCTORS.get(row["doctor_id"], {})
    return {
        "already_booked": True,
        "booking_id": row["id"],
        "doctor": doctor.get("name", row["doctor_id"]),
        "when": when.strftime("%A %d %B %Y, %H:%M"),
        "patient_name": row["patient_name"],
        "fee_inr": doctor.get("fee_inr"),
        "note": "This caller already has this booking. Do NOT book again: confirm it is booked. "
                "If they want a different time, they must cancel this one first.",
    }


def _parse_date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise ValueError("date must be YYYY-MM-DD") from None
