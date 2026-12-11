"""Kairovix Firestore database layer.

Uses separate collections for the new deployment. Naive datetime values
are treated as UTC and booking timestamps are returned as naive UTC.
The caller must authenticate the user before calling these functions.
"""

from datetime import date, datetime, timezone
import hashlib
import uuid

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from firebase_config import db
from settings import SLOTS

USERS = "kairovix_users"
BOOKINGS = "kairovix_bookings"
LOCKS = "kairovix_booking_locks"


def connect():
    """Return the Firestore client (not a SQL connection)."""
    return db


def init_db():
    """Check that Firestore is reachable. Collections are created on writes."""
    list(db.collection(USERS).limit(1).stream())
    list(db.collection(BOOKINGS).limit(1).stream())


def _user_ref(email):
    # Email is a lookup field; hashing avoids invalid document path characters.
    key = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()
    return db.collection(USERS).document(key)


def _profile(email, transaction=None):
    snapshot = _user_ref(email).get(transaction=transaction)
    if not snapshot.exists:
        return None
    data = snapshot.to_dict()
    return {
        "email": email.strip().lower(),
        "lab": data.get("lab", "Unassigned"),
        "role": data.get("role", "user"),
        "disabled": data.get("disabled", False) is not False,
        "session_version": data.get("session_version", 0),
        "active": data.get("active") is True,
    }


def get_user(email):
    return _profile(email)


def _active_user(user, transaction=None):
    # The app must supply the email of a verified, signed-in user.
    profile = _profile(user["email"], transaction)
    if not profile or profile["disabled"] or not profile["active"]:
        raise ValueError("Account not active.")
    if ("session_version" in user and
            user["session_version"] != profile["session_version"]):
        raise ValueError("Session expired. Please sign in again.")
    return profile


def _utc(value):
    if not isinstance(value, datetime):
        raise ValueError("Booking times must be datetime values.")
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _equipment_query(equipment):
    return db.collection(BOOKINGS).where(
        filter=FieldFilter("equipment", "==", equipment)
    )


def _overlap(row, start, end):
    return _utc(row["starts_at"]) < end and _utc(row["ends_at"]) > start


def available_slots(equipment, start, end):
    start, end = _utc(start), _utc(end)
    if start >= end:
        raise ValueError("Enter a valid booking period.")
    used = set()
    for snapshot in _equipment_query(equipment).stream():
        row = snapshot.to_dict()
        if _overlap(row, start, end):
            used.add(row["slot"])
    return [slot for slot in SLOTS.get(equipment, [""]) if slot not in used]


def add_booking(user, name, equipment, slot, start, end):
    start, end = _utc(start), _utc(end)
    if (not name.strip() or start >= end or
            slot not in SLOTS.get(equipment, [""])):
        raise ValueError("Enter a name, valid booking period and equipment slot.")

    booking_id = str(uuid.uuid4())
    booking_ref = db.collection(BOOKINGS).document(booking_id)
    lock_id = hashlib.sha256(equipment.encode("utf-8")).hexdigest()
    lock_ref = db.collection(LOCKS).document(lock_id)

    @firestore.transactional
    def reserve(transaction):
        profile = _active_user(user, transaction)
        # All booking writers for this equipment must use this same lock.
        # Read the lock and existing bookings before performing any writes.
        lock_ref.get(transaction=transaction)
        for snapshot in _equipment_query(equipment).stream(transaction=transaction):
            row = snapshot.to_dict()
            if row["slot"] == slot and _overlap(row, start, end):
                raise ValueError("This equipment slot is already booked for that period.")

        transaction.set(lock_ref, {"updated_at": firestore.SERVER_TIMESTAMP})
        transaction.create(booking_ref, {
            "id": booking_id,
            "name": name.strip(),
            "email": profile["email"],
            "lab": profile["lab"],
            "equipment": equipment,
            "slot": slot,
            "starts_at": start,
            "ends_at": end,
        })

    reserve(db.transaction())


def list_bookings(user, equipment=None, day=None, all_labs=False):
    profile = _active_user(user)
    query = db.collection(BOOKINGS)
    if not (profile["role"] == "admin" and all_labs):
        if profile["lab"] == "Unassigned":
            query = query.where(filter=FieldFilter("email", "==", profile["email"]))
        else:
            query = query.where(filter=FieldFilter("lab", "==", profile["lab"]))
    elif equipment and equipment != "All":
        query = _equipment_query(equipment)

    if isinstance(day, datetime):
        day = day.date()
    elif isinstance(day, str):
        day = date.fromisoformat(day)

    rows = []
    for snapshot in query.stream():
        row = snapshot.to_dict()
        if equipment and equipment != "All" and row["equipment"] != equipment:
            continue
        start = _utc(row["starts_at"])
        if day and start.date() != day:
            continue
        row["id"] = snapshot.id
        row["starts_at"] = start.replace(tzinfo=None)
        row["ends_at"] = _utc(row["ends_at"]).replace(tzinfo=None)
        rows.append(row)

    rows.sort(key=lambda row: row["id"])
    rows.sort(key=lambda row: row["starts_at"], reverse=True)
    return rows


def delete_booking(user, booking_id):
    booking_ref = db.collection(BOOKINGS).document(str(booking_id))

    @firestore.transactional
    def remove(transaction):
        try:
            profile = _active_user(user, transaction)
        except ValueError:
            return False
        if profile["role"] != "admin":
            return False
        if not booking_ref.get(transaction=transaction).exists:
            return False
        transaction.delete(booking_ref)
        return True

    return remove(db.transaction())
