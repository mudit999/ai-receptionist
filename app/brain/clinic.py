"""Demo clinic data. Replace with a real clinic's details (later: from the DB)."""
from datetime import time

CLINIC = {
    "name": "Sharma Family Clinic",
    "city": "Jaipur",
    "address": "12, Malviya Nagar, Jaipur, near the Gaurav Tower",
    "phone": "+91 98290 00000",
    "days_open": "Monday to Saturday (Sunday closed)",
    "hours": "10:00–13:00 and 17:00–20:00",
    "payment": "Cash, UPI and cards",
}

# Monday=0 ... Saturday=5. Sunday closed. The clinic's overall opening;
# each doctor works on some of these days and sessions (below).
OPEN_WEEKDAYS = {0, 1, 2, 3, 4, 5}
MORNING, EVENING = (time(10, 0), time(13, 0)), (time(17, 0), time(20, 0))
SESSIONS = [MORNING, EVENING]
MON_SAT = {0, 1, 2, 3, 4, 5}

DOCTORS = {
    # fee_inr is per doctor, so each doctor can charge a different consultation fee.
    # speciality_hi: how the agent says it to callers, so they can pick the right doctor.
    # days/sessions: when this doctor sees patients. Each doctor can have their
    # own (e.g. a dentist on Mon/Wed/Fri evenings); add more doctors here.
    "dr-sharma": {"name": "Dr. Anil Sharma", "speciality": "General physician",
                  "speciality_hi": "जनरल फिजिशियन (सामान्य डॉक्टर)", "fee_inr": 500,
                  "days": MON_SAT, "sessions": [MORNING, EVENING]},
    "dr-mehta": {"name": "Dr. Priya Mehta", "speciality": "Paediatrician (children)",
                 "speciality_hi": "बच्चों की डॉक्टर (पीडियाट्रिशियन)", "fee_inr": 500,
                 "days": MON_SAT, "sessions": [MORNING, EVENING]},
}

_DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def doctor_days(doctor_id: str | None) -> set[int]:
    return DOCTORS[doctor_id]["days"] if doctor_id in DOCTORS else OPEN_WEEKDAYS


def doctor_sessions(doctor_id: str | None) -> list[tuple[time, time]]:
    return DOCTORS[doctor_id]["sessions"] if doctor_id in DOCTORS else SESSIONS


def schedule_text(doctor_id: str) -> str:
    """"Mon, Wed, Fri 17:00–20:00" (24-hour; the speech converter says it in Hindi)."""
    ds = sorted(doctor_days(doctor_id))
    days = (f"{_DAY_NAMES[ds[0]]}–{_DAY_NAMES[ds[-1]]}" if len(ds) > 2 and ds == list(range(ds[0], ds[-1] + 1))
            else ", ".join(_DAY_NAMES[d] for d in ds))
    hours = " and ".join(f"{s:%H:%M}–{e:%H:%M}" for s, e in doctor_sessions(doctor_id))
    return f"{days} {hours}"


SLOT_MINUTES = 15
TIMEZONE = "Asia/Kolkata"

# Guardrails enforced in code (the LLM can't be talked around them).
MAX_DAYS_AHEAD = 30                    # no bookings further out than this
MAX_BOOKINGS_PER_PHONE_PER_DAY = 3     # stops prank/spam booking; 3 lets one phone book for a family
