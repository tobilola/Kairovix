import os
from pathlib import Path
from datetime import datetime
import uuid
import psycopg
from psycopg.rows import dict_row
from settings import SLOTS


def connect():
    return psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row, connect_timeout=10)


def init_db():
    with connect() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(73489102)')
        conn.execute(Path(__file__).with_name('schema.sql').read_text(), prepare=False)


def get_user(email):
    with connect() as conn:
        return conn.execute('SELECT email, lab, role, disabled, session_version, password_hash IS NOT NULL AS active FROM users WHERE email=%s', (email,)).fetchone()


def available_slots(equipment, start, end):
    with connect() as conn:
        rows = conn.execute('SELECT slot FROM bookings WHERE equipment=%s AND starts_at < %s AND ends_at > %s', (equipment, end, start)).fetchall()
    used = {r['slot'] for r in rows}
    return [s for s in SLOTS.get(equipment, ['']) if s not in used]


def add_booking(user, name, equipment, slot, start, end):
    if not name.strip() or start >= end or slot not in SLOTS.get(equipment, ['']):
        raise ValueError('Enter a name, valid booking period and equipment slot.')
    with connect() as conn:
        inserted = conn.execute('''INSERT INTO bookings (id,name,email,lab,equipment,slot,starts_at,ends_at)
                        SELECT %s,%s,email,lab,%s,%s,%s,%s FROM users
                        WHERE email=%s AND NOT disabled AND password_hash IS NOT NULL''',
                     (str(uuid.uuid4()), name.strip(), equipment, slot, start, end, user['email']))
        # If account disabled during a booking, do not report success.
        if inserted.rowcount != 1:
            raise ValueError('Account not active.')


def list_bookings(user, equipment=None, day=None, all_labs=False):
    conditions, args = [], []
    if not (user['role'] == 'admin' and all_labs):
        if user['lab'] == 'Unassigned':
            conditions.append('email=%s'); args.append(user['email'])
        else:
            conditions.append('lab=%s'); args.append(user['lab'])
    if equipment and equipment != 'All':
        conditions.append('equipment=%s'); args.append(equipment)
    if day:
        conditions.append('starts_at::date=%s'); args.append(day)
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    with connect() as conn:
        return conn.execute('SELECT * FROM bookings' + where + ' ORDER BY starts_at DESC, id', args).fetchall()


def delete_booking(user, booking_id):
    with connect() as conn:
        return conn.execute('''DELETE FROM bookings WHERE id=%s AND EXISTS
               (SELECT 1 FROM users WHERE email=%s AND role='admin' AND NOT disabled AND password_hash IS NOT NULL)''',
               (booking_id, user['email'])).rowcount == 1
