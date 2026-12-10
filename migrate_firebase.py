"""One-time migration. Firebase access is read-only; PostgreSQL dry-run by default."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import psycopg
from psycopg.types.json import Jsonb
from database import connect, init_db
from settings import infer_lab, normalize_email, parse_time, SLOTS


def json_default(value):
    if isinstance(value, datetime):
        return value.isoformat()
    # The original app stores scalar fields; other Firestore field types need review.
    raise TypeError(f'Unsupported Firestore field type: {type(value).__name__}')


def fetch_source():
    import firebase_admin
    from firebase_admin import credentials, firestore, auth
    app = firebase_admin.initialize_app(credentials.Certificate(os.environ['GOOGLE_APPLICATION_CREDENTIALS']))
    db = firestore.client(app=app)
    bookings = [{'id': d.id, 'data': d.to_dict()} for d in db.collection('bookings').stream()]
    users = []
    for u in auth.list_users(app=app).iterate_all():
        users.append({'uid':u.uid,'email':u.email,'disabled':u.disabled,'email_verified':u.email_verified,
                      'display_name':u.display_name,'phone_number':u.phone_number,
                      'providers':[p.provider_id for p in u.provider_data]})
    return {'bookings':bookings,'users':users,'exported_at':datetime.now(timezone.utc).isoformat()}


def write_private(path, content):
    # Refuse to overwrite an existing export; restrict local file permissions.
    fd = os.open(path, os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:
        json.dump(content,f,default=json_default,indent=2)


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


def migrate(source, apply=False, allow_archive_only=False):
    init_db()
    report = {'source_users':len(source['users']),'source_bookings':len(source['bookings']), 'users_inserted':0,
              'users_existing':0,'bookings_inserted':0,'bookings_existing':0,'issues':[],'applied':False}
    with connect() as conn:
        # Run against a fresh target while the application is offline.
        conn.execute('SELECT pg_advisory_xact_lock(73489103)')
        for u in source['users']:
            try:
                email = normalize_email(u.get('email') or '')
                with conn.transaction():
                    current = conn.execute('SELECT firebase_uid FROM users WHERE email=%s',(email,)).fetchone()
                    if current:
                        if current['firebase_uid'] != u['uid']:
                            raise ValueError('Email already exists with different source identity')
                        report['users_existing'] += 1
                    else:
                        conn.execute('INSERT INTO users(email,lab,disabled,firebase_uid) VALUES (%s,%s,%s,%s)',
                                     (email,infer_lab(email),bool(u.get('disabled')),u['uid']))
                        report['users_inserted'] += 1
            except (ValueError,psycopg.IntegrityError) as e:
                report['issues'].append({'type':'user','id':u['uid'],'reason':str(e)})
        for r in sorted(source['bookings'],key=lambda r:(str(r['data'].get('timestamp','')),r['id'])):
            if conn.execute('SELECT 1 FROM firebase_booking_archive WHERE id=%s',(r['id'],)).fetchone():
                report['bookings_existing'] += 1; continue
            try:
                with conn.transaction():
                    conn.execute('''INSERT INTO bookings(id,name,email,lab,equipment,slot,starts_at,ends_at,created_at)
                                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,COALESCE(%s,now()))''',booking_values(r))
                status = 'imported'; report['bookings_inserted'] += 1
            except (ValueError,KeyError,TypeError,AttributeError,psycopg.IntegrityError) as e:
                status = 'archive_only'
                report['issues'].append({'type':'booking','id':r['id'],'reason':str(e)})
            conn.execute('INSERT INTO firebase_booking_archive(id,original,import_status) VALUES (%s,%s,%s)',
                         (r['id'],Jsonb(json.loads(json.dumps(r['data'],default=json_default))),status))
        if apply and (not report['issues'] or allow_archive_only):
            report['applied'] = True
        else:
            conn.rollback()
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument('--backup',help='Read Firebase and write a NEW private JSON backup')
    src.add_argument('--from-backup',help='Read an existing backup; no Firebase access')
    p.add_argument('--backup-only',action='store_true')
    p.add_argument('--apply',action='store_true',help='Commit import rather than roll back')
    p.add_argument('--allow-archive-only',action='store_true',help='Commit despite reviewed issues; affected bookings are archived, not active; invalid users stay in backup')
    p.add_argument('--report',help='New private JSON report path')
    args = p.parse_args()
    if args.backup:
        if Path(args.backup).exists(): p.error('Backup already exists; choose a new name')
        source = fetch_source(); write_private(args.backup,source)
        # Read the exact serialized export that will be used for recovery.
        source = json.loads(Path(args.backup).read_text())
    else:
        source = json.loads(Path(args.from_backup).read_text())
    print(f"Source: {len(source['users'])} users, {len(source['bookings'])} bookings")
    if args.backup_only: return
    report = migrate(source,args.apply,args.allow_archive_only)
    if args.report: write_private(args.report,report)
    print(json.dumps({**report,'issues':len(report['issues'])},indent=2))
    if report['issues']:
        print('Review the private report before cutover. Invalid records are not silently scheduled.')
    if not report['applied']:
        print('Import rolled back (schema may have been initialized).')
    if report['issues'] and not report['applied']:
        raise SystemExit(2)

if __name__ == '__main__':
    main()
