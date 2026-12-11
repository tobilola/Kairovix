"""Kairovix PostgreSQL database layer; booking timestamps are lab-local wall time."""
import os
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from settings import EQUIPMENT_LIST, SLOTS, normalize_email


def connect():
    url = os.getenv('DATABASE_URL')
    if not url:
        raise RuntimeError('Set DATABASE_URL in the hosting environment.')
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=10)


def init_db():
    schema = Path(__file__).with_name('schema.sql').read_text(encoding='utf-8')
    with connect() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(73489104)')
        conn.execute(schema, prepare=False)


def _profile(conn, email, lock=False):
    sql = '''SELECT email, lab, role, disabled, session_version,
                    (password_hash IS NOT NULL AND password_hash <> '') AS active
             FROM users WHERE email = %s'''
    if lock:
        sql += ' FOR UPDATE'
    return conn.execute(sql, (normalize_email(email),)).fetchone()


def get_user(email):
    if not email:
        return None
    with connect() as conn:
        return _profile(conn, email)


def _active_user(conn, user, lock=False):
    if not user or not user.get('email'):
        raise ValueError('Sign in first.')
    profile = _profile(conn, user['email'], lock)
    if (not profile or profile['disabled'] or not profile['active'] or
            user.get('session_version') != profile['session_version']):
        raise ValueError('Account inactive or session expired. Please sign in again.')
    return profile


def _local(value):
    if not isinstance(value, datetime):
        raise ValueError('Booking times must be datetime values.')
    if value.tzinfo is not None and value.utcoffset() is not None:
        value = value.astimezone(ZoneInfo(os.getenv('LAB_TIMEZONE', 'America/New_York'))).replace(tzinfo=None)
    return value


def _period(equipment, start, end):
    if equipment not in EQUIPMENT_LIST:
        raise ValueError('Unknown equipment.')
    start, end = _local(start), _local(end)
    if start >= end:
        raise ValueError('Enter a valid booking period.')
    return start, end


def available_slots(equipment, start, end):
    start, end = _period(equipment, start, end)
    with connect() as conn:
        rows = conn.execute('''SELECT DISTINCT slot FROM bookings
            WHERE equipment = %s AND starts_at < %s AND ends_at > %s''',
            (equipment, end, start)).fetchall()
    used = {row['slot'] for row in rows}
    return [slot for slot in SLOTS.get(equipment, ['']) if slot not in used]


def add_booking(user, name, equipment, slot, start, end):
    start, end = _period(equipment, start, end)
    if not isinstance(name, str) or not name.strip() or slot not in SLOTS.get(equipment, ['']):
        raise ValueError('Enter a name and valid equipment slot.')
    booking_id = str(uuid.uuid4())
    with connect() as conn:
        profile = _active_user(conn, user, lock=True)
        # The schema's exclusion constraint atomically prevents overlapping bookings.
        conn.execute('''INSERT INTO bookings
            (id, name, email, lab, equipment, slot, starts_at, ends_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)''',
            (booking_id, name.strip(), profile['email'], profile['lab'],
             equipment, slot, start, end))
    return booking_id


def list_bookings(user, equipment=None, day=None, all_labs=False):
    with connect() as conn:
        profile = _active_user(conn, user, lock=True)
        filters, params = [], []
        if not (profile['role'] == 'admin' and all_labs):
            if profile['lab'] == 'Unassigned':
                filters.append('email = %s')
                params.append(profile['email'])
            else:
                filters.append('lab = %s')
                params.append(profile['lab'])
        if equipment and equipment != 'All':
            if equipment not in EQUIPMENT_LIST:
                raise ValueError('Unknown equipment.')
            filters.append('equipment = %s')
            params.append(equipment)
        if day is not None:
            if isinstance(day, datetime):
                day = _local(day).date()
            elif isinstance(day, str):
                day = date.fromisoformat(day)
            if not isinstance(day, date):
                raise ValueError('Invalid booking date.')
            filters.append('starts_at < %s AND ends_at > %s')
            params.extend((datetime.combine(day + timedelta(days=1), datetime.min.time()),
                           datetime.combine(day, datetime.min.time())))
        sql = 'SELECT id, name, email, lab, equipment, slot, starts_at, ends_at FROM bookings'
        if filters:
            sql += ' WHERE ' + ' AND '.join(filters)
        sql += ' ORDER BY starts_at DESC, id'
        return conn.execute(sql, params).fetchall()


def delete_booking(user, booking_id):
    with connect() as conn:
        try:
            profile = _active_user(conn, user, lock=True)
        except ValueError:
            return False
        if profile['role'] != 'admin':
            return False
        return conn.execute('DELETE FROM bookings WHERE id = %s', (str(booking_id),)).rowcount == 1
