"""Trusted operator CLI. Run against DATABASE_URL; do not share DB credentials."""
import argparse
import os
from database import connect, init_db
from accounts import _new_code
from settings import infer_lab, normalize_email


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('init')
    inv = sub.add_parser('invite', help='Create member or issue reset code for existing account')
    inv.add_argument('email'); inv.add_argument('--lab'); inv.add_argument('--admin', action='store_true')
    lab = sub.add_parser('set-lab'); lab.add_argument('email'); lab.add_argument('lab')
    disable = sub.add_parser('disable'); disable.add_argument('email')
    args = p.parse_args()
    init_db()
    if args.cmd == 'init':
        print('Schema ready.'); return
    email = normalize_email(args.email)
    with connect() as conn:
        if args.cmd == 'invite':
            if args.admin and email != normalize_email(os.environ['ADMIN_EMAIL']):
                p.error('--admin email must match ADMIN_EMAIL')
            conn.execute('INSERT INTO users(email,lab,role) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                         (email,args.lab or infer_lab(email),'admin' if args.admin else 'member'))
            row = conn.execute('SELECT disabled FROM users WHERE email=%s FOR UPDATE', (email,)).fetchone()
            if row['disabled']:
                p.error('Account disabled; review before re-enabling manually.')
            if args.admin:
                conn.execute("UPDATE users SET role='admin' WHERE email=%s", (email,))
            if args.lab:
                conn.execute('UPDATE users SET lab=%s WHERE email=%s', (args.lab,email))
            code = _new_code(conn,email)
        elif args.cmd == 'set-lab':
            if not conn.execute('UPDATE users SET lab=%s WHERE email=%s', (args.lab,email)).rowcount:
                p.error('Account not found')
        elif args.cmd == 'disable':
            conn.execute('UPDATE users SET disabled=true, session_version=session_version+1 WHERE email=%s', (email,))
            conn.execute('DELETE FROM account_codes WHERE email=%s', (email,))
    if args.cmd == 'invite':
        print('Private one-time code (expires in 1 hour; send securely to verified owner):')
        print(code)
    else:
        print('Updated.')

if __name__ == '__main__':
    main()
