"""One-time Firebase export and PostgreSQL import. Dry run unless --apply."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import psycopg
from psycopg.types.json import Jsonb
from database import connect, init_db
from firebase_passwords import pack_hash, decode64, parameters
from settings import infer_lab, normalize_email, parse_time, SLOTS


def json_default(value):
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f'Unsupported Firestore field type: {type(value).__name__}')


def fetch_source():
    import firebase_admin
    from firebase_admin import credentials, firestore, auth
    app = firebase_admin.initialize_app(credentials.Certificate(os.environ['GOOGLE_APPLICATION_CREDENTIALS']))
    db = firestore.client(app=app)
    collections = {c.id for c in db.collections()}
    if collections - {'bookings'}:
        raise RuntimeError('Unexpected Firestore collections; inventory and review before export.')
    bookings = []
    for d in db.collection('bookings').stream():
        if any(d.reference.collections()):
            raise RuntimeError('Unexpected booking subcollections; review before export.')
        bookings.append({'id': d.id, 'data': d.to_dict()})
    users = []
    for u in auth.list_users(app=app).iterate_all():
        users.append({'uid':u.uid,'email':u.email,'disabled':u.disabled,'email_verified':u.email_verified,
                      'display_name':u.display_name,'phone_number':u.phone_number,
                      'photo_url':u.photo_url, 'custom_claims':u.custom_claims or {},
                      'created_ms':u.user_metadata.creation_timestamp,
                      'last_sign_in_ms':u.user_metadata.last_sign_in_timestamp,
                      'providers':[p.provider_id for p in u.provider_data],
                      'password_hash':u.password_hash, 'password_salt':u.password_salt})
    return {'format_version':2,'project_id':app.project_id,'collections':sorted(collections),
            'bookings':bookings,'users':users,'exported_at':datetime.now(timezone.utc).isoformat()}


def write_private(path, content):
    # Serialize before creating the file; no half-written export on encoding failure.
    data = json.dumps(content,default=json_default,indent=2)
    fd = os.open(path, os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as f:
        f.write(data)


def booking_values(record):
    d = record['data']
    start = parse_time(d['start_date'],d['start_time'])
    end = parse_time(d['end_date'],d['end_time'])
    if start >= end:
        raise ValueError('End must be later than start')
    eq = d['equipment']; slot = d.get('slot') or ''
    if not isinstance(eq,str) or not eq.strip() or slot not in SLOTS.get(eq,['']):
        raise ValueError('Missing equipment or invalid slot')
    timestamp = d.get('timestamp')
    created = None
    if timestamp:
        created = timestamp if isinstance(timestamp,datetime) else datetime.fromisoformat(timestamp.replace('Z','+00:00'))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
    return (record['id'],d.get('name') or '',(d.get('email') or '').strip().lower(),d.get('lab') or 'Unassigned',eq,slot,start,end,created)


def user_values(u, signer_key):
    email = normalize_email(u.get('email') or '')
    if not u.get('password_hash') or not u.get('password_salt'):
        raise ValueError('Password hash or salt unavailable; verify export permission and provider')
    if len(decode64(u['password_hash'])) != len(signer_key):
        raise ValueError('Password hash length does not match configured signer key')
    stored = pack_hash(u['password_hash'], u['password_salt'])
    # Match the original app's lab inference. Review archived custom claims and
    # compare lab assignments with source records before cutover.
    lab = infer_lab(email)
    role = 'admin' if email == os.getenv('ADMIN_EMAIL','').strip().lower() else 'member'
    claims = u.get('custom_claims') or {}
    if claims.get('role') not in (None, role) or (claims.get('admin') is True and role != 'admin'):
        raise ValueError('Source role requires administrator review')
    if claims.get('lab') not in (None, lab):
        raise ValueError('Source lab claim differs from inferred lab; review required')
    created = datetime.fromtimestamp(u['created_ms']/1000, timezone.utc) if u.get('created_ms') else None
    return (email,lab,role,bool(u.get('disabled')),u['uid'],stored,created)


def migrate(source, apply=False):
    if source.get('format_version') != 2:
        raise ValueError('New password-inclusive export required')
    if not os.getenv('ADMIN_EMAIL','').strip():
        raise RuntimeError('Set ADMIN_EMAIL to the verified existing administrator before migration.')
    signer_key, *_ = parameters()
    init_db()
    report = {'source_users':len(source['users']),'source_bookings':len(source['bookings']), 'users_inserted':0,
              'users_existing':0,'bookings_inserted':0,'bookings_existing':0,'issues':[],'applied':False}
    with connect() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(73489103)')
        for u in source['users']:
            try:
                values = user_values(u, signer_key)
                with conn.transaction():
                    current = conn.execute('SELECT firebase_uid FROM users WHERE email=%s',(values[0],)).fetchone()
                    if current:
                        archive = conn.execute('SELECT 1 FROM firebase_user_archive WHERE uid=%s',(u['uid'],)).fetchone()
                        if current['firebase_uid'] != u['uid'] or not archive:
                            raise ValueError('Existing target identity requires review')
                        report['users_existing'] += 1
                    else:
                        conn.execute('''INSERT INTO users(email,lab,role,disabled,firebase_uid,password_hash,created_at)
                                     VALUES (%s,%s,%s,%s,%s,%s,COALESCE(%s,now()))''',values)
                        metadata = {k:v for k,v in u.items() if k not in ('password_hash','password_salt')}
                        conn.execute('INSERT INTO firebase_user_archive(uid,original) VALUES (%s,%s)',(u['uid'],Jsonb(metadata)))
                        report['users_inserted'] += 1
            except (ValueError,TypeError,KeyError,psycopg.IntegrityError) as e:
                report['issues'].append({'type':'user','id':u['uid'],'reason':type(e).__name__ + ': ' + (str(e) if isinstance(e,ValueError) else 'Review private source record and target constraints')})
        for r in sorted(source['bookings'],key=lambda r:(str(r['data'].get('timestamp','')),r['id'])):
            prior = conn.execute('SELECT original,import_status FROM firebase_booking_archive WHERE id=%s',(r['id'],)).fetchone()
            if prior:
                if prior['import_status'] != 'imported' or prior['original'] != r['data'] or not conn.execute('SELECT 1 FROM bookings WHERE id=%s',(r['id'],)).fetchone():
                    report['issues'].append({'type':'booking','id':r['id'],'reason':'Previously archived booking requires review'})
                else:
                    report['bookings_existing'] += 1
                continue
            try:
                with conn.transaction():
                    conn.execute('''INSERT INTO bookings(id,name,email,lab,equipment,slot,starts_at,ends_at,created_at)
                                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,COALESCE(%s,now()))''',booking_values(r))
                    conn.execute('INSERT INTO firebase_booking_archive(id,original,import_status) VALUES (%s,%s,%s)',
                                 (r['id'],Jsonb(r['data']),'imported'))
                report['bookings_inserted'] += 1
            except (ValueError,KeyError,TypeError,AttributeError,psycopg.IntegrityError) as e:
                report['issues'].append({'type':'booking','id':r['id'],'reason':type(e).__name__ + ': review original booking in private backup'})
        # Strict migration: no partial commits when any user or booking fails.
        if apply and not report['issues']:
            report['applied'] = True
        else:
            conn.rollback()
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument('--backup',help='Read Firebase and write a NEW private JSON backup outside Git')
    src.add_argument('--from-backup',help='Read an existing private backup; no Firebase access')
    p.add_argument('--backup-only',action='store_true')
    p.add_argument('--apply',action='store_true',help='Commit only if all records pass')
    p.add_argument('--report',help='New private JSON report path')
    args = p.parse_args()
    if args.backup:
        if Path(args.backup).exists(): p.error('Backup already exists; choose a new name')
        source = fetch_source(); write_private(args.backup,source)
        source = json.loads(Path(args.backup).read_text(encoding='utf-8'))
    else:
        source = json.loads(Path(args.from_backup).read_text(encoding='utf-8'))
    print(f"Source: {len(source['users'])} users, {len(source['bookings'])} bookings")
    missing = sum(not u.get('password_hash') or not u.get('password_salt') for u in source['users'])
    print(f'Users missing password hash or salt: {missing}')
    if args.backup_only:
        if missing: raise SystemExit(2)
        return
    if args.report and Path(args.report).exists(): p.error('Report already exists; choose a new name')
    report = migrate(source,args.apply)
    if args.report: write_private(args.report,report)
    print(json.dumps({**report,'issues':len(report['issues'])},indent=2))
    if report['issues']:
        print('Review the private report and backup; no records committed.')
    if not report['applied']:
        print('Import rolled back (schema may have been initialized).')
    if report['issues']:
        raise SystemExit(2)

if __name__ == '__main__':
    main()
