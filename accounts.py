"""Postgres authentication with Firebase SCRYPT compatibility and Argon2id upgrades."""
import hashlib
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from database import connect
from settings import infer_lab, normalize_email
from firebase_passwords import PREFIX, verify_legacy

PH = PasswordHasher()
DUMMY_HASH = PH.hash(secrets.token_urlsafe(32))


def _limit(conn, bucket, count, minutes):
    row = conn.execute('''INSERT INTO auth_limits(bucket) VALUES (%s)
        ON CONFLICT (bucket) DO UPDATE SET
        attempts=CASE WHEN auth_limits.window_start < now() - %s * interval '1 minute' THEN 1 ELSE auth_limits.attempts+1 END,
        window_start=CASE WHEN auth_limits.window_start < now() - %s * interval '1 minute' THEN now() ELSE auth_limits.window_start END
        RETURNING attempts''', (bucket, minutes, minutes)).fetchone()
    return row['attempts'] <= count


def _allowed(conn, operation, email, count):
    global_ok = _limit(conn, operation + ':global', 1000, 15)
    return global_ok and _limit(conn, operation + ':' + email, count, 15)


def authenticate(email, password):
    email = normalize_email(email)
    if not isinstance(password, str) or len(password) > 1024:
        return None
    # Commit rate limit updates before expensive password verification.
    with connect() as conn:
        if not _allowed(conn, 'login', email, 8):
            return None
        user = conn.execute('SELECT password_hash, disabled, session_version FROM users WHERE email=%s', (email,)).fetchone()
    stored = user['password_hash'] if user and not user['disabled'] else None
    legacy = bool(stored and stored.startswith(PREFIX))
    try:
        valid = verify_legacy(stored, password) if legacy else PH.verify(stored or DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        valid = False
    if not valid or not stored:
        return None
    upgraded = PH.hash(password) if legacy or PH.check_needs_rehash(stored) else None
    # Recheck the account after verification; do not overwrite a concurrent reset.
    with connect() as conn:
        current = conn.execute('SELECT password_hash, disabled, session_version FROM users WHERE email=%s FOR UPDATE', (email,)).fetchone()
        if (not current or current['disabled'] or current['password_hash'] != stored
                or current['session_version'] != user['session_version']):
            return None
        if upgraded:
            conn.execute('UPDATE users SET password_hash=%s WHERE email=%s', (upgraded, email))
        return current['session_version']


def _new_code(conn, email):
    code = secrets.token_urlsafe(32)
    conn.execute('''INSERT INTO account_codes(email,digest,expires_at) VALUES (%s,%s,now()+interval '1 hour')
        ON CONFLICT(email) DO UPDATE SET digest=EXCLUDED.digest,expires_at=EXCLUDED.expires_at''',
        (email, hashlib.sha256(code.encode()).hexdigest()))
    return code


def email_enabled():
    return all(os.getenv(k) for k in ('SMTP_HOST','SMTP_USER','SMTP_PASSWORD','SMTP_FROM'))


def _send(email, code):
    msg = EmailMessage()
    msg['From'] = os.environ['SMTP_FROM']
    msg['To'] = email
    msg['Subject'] = 'Kairovix account activation / password reset'
    msg.set_content('Enter this one-time code in Kairovix under Activate / Reset password. It expires in one hour.\n\n' + code + '\n\nIgnore this message if you did not request it.')
    port = int(os.getenv('SMTP_PORT','587'))
    if port == 465:
        with smtplib.SMTP_SSL(os.environ['SMTP_HOST'], port, timeout=15, context=ssl.create_default_context()) as smtp:
            smtp.login(os.environ['SMTP_USER'], os.environ['SMTP_PASSWORD']); smtp.send_message(msg)
    else:
        with smtplib.SMTP(os.environ['SMTP_HOST'], port, timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context()); smtp.login(os.environ['SMTP_USER'], os.environ['SMTP_PASSWORD']); smtp.send_message(msg)


def request_code(email, signup=False):
    email = normalize_email(email)
    if not email_enabled():
        raise ValueError('Email delivery is not configured. Ask your Kairovix administrator for an activation/reset code.')
    with connect() as conn:
        if not _allowed(conn, 'code', email, 3):
            return
        if signup and email != os.getenv('ADMIN_EMAIL','').strip().lower():
            conn.execute('INSERT INTO users(email,lab) VALUES (%s,%s) ON CONFLICT DO NOTHING', (email,infer_lab(email)))
        row = conn.execute('SELECT disabled FROM users WHERE email=%s FOR UPDATE', (email,)).fetchone()
        if not row or row['disabled']:
            return
        code = _new_code(conn,email)
    _send(email,code)


def redeem_code(email, code, password):
    email = normalize_email(email)
    if not 12 <= len(password) <= 1024:
        raise ValueError('Use a password of at least 12 characters (maximum 1024).')
    if len(code) > 128:
        return False
    with connect() as conn:
        if not _allowed(conn, 'redeem', email, 8):
            return False
        row = conn.execute('SELECT disabled FROM users WHERE email=%s FOR UPDATE', (email,)).fetchone()
        if not row or row['disabled']:
            return False
        saved = conn.execute('SELECT digest FROM account_codes WHERE email=%s AND expires_at>now() FOR UPDATE', (email,)).fetchone()
        if not saved or not secrets.compare_digest(saved['digest'],hashlib.sha256(code.strip().encode()).hexdigest()):
            return False
        conn.execute('UPDATE users SET password_hash=%s, session_version=session_version+1 WHERE email=%s', (PH.hash(password),email))
        conn.execute('DELETE FROM account_codes WHERE email=%s', (email,))
        return True
