"""SQLite booking store. A UNIQUE(doctor_id, slot_start) constraint makes
double-booking impossible even if two calls race for the same slot."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.brain.clinic import (DOCTORS, MAX_DAYS_AHEAD, SLOT_MINUTES, TIMEZONE, doctor_days,
                              doctor_sessions)

TZ = ZoneInfo(TIMEZONE)

SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doctor_id TEXT NOT NULL,
    slot_start TEXT NOT NULL,          -- ISO local time, Asia/Kolkata
    patient_name TEXT NOT NULL,
    patient_phone TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked'
);
-- Partial index: only *active* bookings must be unique, so a cancelled slot can be rebooked.
CREATE UNIQUE INDEX IF NOT EXISTS one_booking_per_slot
    ON bookings (doctor_id, slot_start) WHERE status = 'booked';
"""


class SlotTaken(Exception):
    pass


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # -- availability -------------------------------------------------------
    @staticmethod
    def all_slots(day: date, doctor_id: str | None = None) -> list[datetime]:
        """Bookable times that day: the doctor's own days and sessions, or the
        clinic's opening hours when no doctor is given."""
        if day.weekday() not in doctor_days(doctor_id):
            return []
        out = []
        for start, end in doctor_sessions(doctor_id):
            t = datetime.combine(day, start, TZ)
            stop = datetime.combine(day, end, TZ)
            while t < stop:
                out.append(t)
                t += timedelta(minutes=SLOT_MINUTES)
        return out

    def free_slots(self, doctor_id: str, day: date, now: datetime | None = None) -> list[datetime]:
        now = now or datetime.now(TZ)
        taken = {
            r["slot_start"]
            for r in self.db.execute(
                "SELECT slot_start FROM bookings WHERE doctor_id=? AND status='booked' AND slot_start LIKE ?",
                (doctor_id, f"{day.isoformat()}%"),
            )
        }
        return [s for s in self.all_slots(day, doctor_id) if s > now and s.isoformat() not in taken]

    # -- booking ------------------------------------------------------------
    def book(self, doctor_id: str, slot: datetime, name: str, phone: str, now: datetime | None = None) -> int:
        now = now or datetime.now(TZ)
        if doctor_id not in DOCTORS:
            raise ValueError("unknown doctor")
        if slot <= now:
            raise ValueError("that time is in the past")
        if (slot.date() - now.date()).days > MAX_DAYS_AHEAD:
            raise ValueError(f"bookings can only be made up to {MAX_DAYS_AHEAD} days ahead; "
                             "ask the caller for a nearer day")
        if slot not in self.all_slots(slot.date(), doctor_id):
            raise ValueError(f"{DOCTORS[doctor_id]['name']} does not see patients at that time; check availability again")
        try:
            with self.db:
                cur = self.db.execute(
                    "INSERT INTO bookings (doctor_id, slot_start, patient_name, patient_phone, created_at)"
                    " VALUES (?,?,?,?,?)",
                    (doctor_id, slot.isoformat(), name, phone, now.isoformat()),
                )
        except sqlite3.IntegrityError:
            raise SlotTaken() from None
        return int(cur.lastrowid)

    def active_bookings(self, phone: str, doctor_id: str, day: date):
        """Active bookings for this phone with this doctor on this day."""
        return self.db.execute(
            "SELECT * FROM bookings WHERE patient_phone=? AND doctor_id=? AND status='booked' AND slot_start LIKE ?",
            (phone, doctor_id, f"{day.isoformat()}%"),
        ).fetchall()

    def bookings_made_today(self, phone: str, now: datetime | None = None) -> int:
        """Active bookings this phone made today (for the per-phone daily limit)."""
        now = now or datetime.now(TZ)
        return self.db.execute(
            "SELECT COUNT(*) FROM bookings WHERE patient_phone=? AND status='booked' AND created_at LIKE ?",
            (phone, f"{now.date().isoformat()}%"),
        ).fetchone()[0]

    def cancel(self, booking_id: int, phone: str) -> bool:
        with self.db:
            cur = self.db.execute(
                "UPDATE bookings SET status='cancelled' WHERE id=? AND patient_phone=? AND status='booked'",
                (booking_id, phone),
            )
        return cur.rowcount == 1
