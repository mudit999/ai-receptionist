"""The brain's memory of what it *did* during a call.

The voice platform sends only the spoken text each turn, never our tool calls
or their results. So the LLM forgot that it had already booked, and booked
again when the caller said "thank you". We already save every tool result in
the call log; this turns them into a short note added to the system prompt.

Facts come from the tools (booking numbers, real times), not from what the
LLM said, so the model is told to trust them over the conversation.
"""
from __future__ import annotations

from typing import Iterable


def call_memory(events: Iterable[dict]) -> str:
    """A few plain lines describing tool results so far in this call ("" if none)."""
    bookings: dict[int, str] = {}       # booking id -> line (latest state wins)
    availability: dict[tuple, str] = {}  # (doctor, date) -> line, latest check only
    other: list[str] = []

    for ev in events:
        if ev.get("kind") != "tool":
            continue
        d = ev["data"]
        name, args, res = d.get("name"), d.get("args") or {}, d.get("result") or {}
        if not isinstance(args, dict) or not isinstance(res, dict):
            continue
        if name == "book_appointment" and (res.get("booked") or res.get("already_booked")):
            bookings[res["booking_id"]] = (
                f"Booked #{res['booking_id']}: {res.get('doctor')}, {res.get('when')}, "
                f"patient {args.get('patient_name')}, phone {args.get('patient_phone')}, "
                f"fee ₹{res.get('fee_inr')}. Status: booked."
            )
        elif name == "cancel_appointment" and res.get("cancelled"):
            bid = args.get("booking_id")
            bookings[bid] = f"Booking #{bid} was cancelled in this call."
        elif name == "check_availability" and ("suggest" in res or "free_times" in res):
            key = (res.get("doctor"), res.get("date"))
            availability.pop(key, None)  # keep the latest check, in order
            times = ", ".join(res.get("suggest") or res.get("free_times") or []) or "none"
            day = f" ({res['summary']})" if res.get("summary") else ""
            availability[key] = f"Times offered for {res.get('doctor')} on {res.get('date')}: {times}{day}" + (
                f" ({res['note']})" if res.get("note") else "")
        elif name == "transfer_to_human":
            other.append(f"Staff handover requested: {args.get('reason', '')}.")

    lines = [*bookings.values(), *list(availability.values())[-2:], *other]
    if not lines:
        return ""
    return (
        "\n\nDone so far in this call (from the clinic system; trust this over the conversation):\n"
        + "\n".join(f"- {line}" for line in lines)
        + "\nIf a booking above already covers what the caller wants, do NOT call book_appointment again."
          "\nYou may reuse the times above; check availability again only for a different doctor, day or"
          " preference."
    )
