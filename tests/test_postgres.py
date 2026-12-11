import os
import unittest
from datetime import datetime
from uuid import uuid4
from unittest.mock import patch

@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'),'Requires disposable PostgreSQL TEST_DATABASE_URL')
class PostgresTest(unittest.TestCase):
    def test_booking_constraints_and_account(self):
        import psycopg
        from database import init_db, connect, add_booking, list_bookings
        from accounts import _new_code, redeem_code, authenticate
        old = os.environ.get('DATABASE_URL')
        os.environ['DATABASE_URL'] = os.environ['TEST_DATABASE_URL']
        email = str(uuid4())+'@example.test'
        equipment = 'IncuCyte'
        try:
            init_db()
            with connect() as conn:
                conn.execute('INSERT INTO users(email,lab) VALUES (%s,%s)',(email,'Unassigned'))
                code = _new_code(conn,email)
            self.assertTrue(redeem_code(email,code,'a test password 1234'))
            self.assertFalse(redeem_code(email,code,'a test password 1234'))
            version = authenticate(email,'a test password 1234')
            self.assertIsNotNone(version)
            user={'email':email,'session_version':version}
            a,b,c = (datetime(2026,12,10,h) for h in [9,10,11])
            add_booking(user,'Test',equipment,'Top Left',a,b)
            with self.assertRaises(psycopg.errors.ExclusionViolation): add_booking(user,'Test',equipment,'Top Left',a,b)
            add_booking(user,'Test',equipment,'Top Left',b,c)
            self.assertEqual(len(list_bookings(user,equipment)),2)
        finally:
            try:
                with connect() as conn:
                    conn.execute('DELETE FROM bookings WHERE email=%s',(email,))
                    conn.execute('DELETE FROM users WHERE email=%s',(email,))
            finally:
                if old is None: os.environ.pop('DATABASE_URL',None)
                else: os.environ['DATABASE_URL']=old

    def test_legacy_upgrade_and_migration_rollback(self):
        from accounts import authenticate
        from database import connect, init_db
        from migrate_firebase import migrate
        from test_firebase_passwords import SIGNER, SALT, HASH, PASSWORD
        email = str(uuid4()) + '@example.test'
        uid = str(uuid4())
        config = {'DATABASE_URL': os.environ['TEST_DATABASE_URL'],
                  'ADMIN_EMAIL': email, 'FIREBASE_SCRYPT_SIGNER_KEY': SIGNER,
                  'FIREBASE_SCRYPT_SALT_SEPARATOR': 'Bw==',
                  'FIREBASE_SCRYPT_ROUNDS': '8', 'FIREBASE_SCRYPT_MEM_COST': '14'}
        source = {'format_version': 2, 'bookings': [], 'users': [
            {'uid': uid, 'email': email, 'password_hash': HASH,
             'password_salt': SALT, 'disabled': False}]}
        with patch.dict(os.environ, config):
            init_db()
            try:
                dry = migrate(source)
                self.assertFalse(dry['applied'])
                self.assertEqual(dry['issues'], [])
                with connect() as conn:
                    self.assertIsNone(conn.execute('SELECT email FROM users WHERE email=%s', (email,)).fetchone())
                self.assertTrue(migrate(source, apply=True)['applied'])
                self.assertIsNone(authenticate(email, 'wrong'))
                self.assertIsNotNone(authenticate(email, PASSWORD))
                with connect() as conn:
                    user = conn.execute('SELECT password_hash,role FROM users WHERE email=%s', (email,)).fetchone()
                    self.assertTrue(user['password_hash'].startswith('$argon2id$'))
                    self.assertEqual(user['role'], 'admin')
                self.assertIsNotNone(authenticate(email, PASSWORD))
            finally:
                with connect() as conn:
                    conn.execute('DELETE FROM firebase_user_archive WHERE uid=%s', (uid,))
                    conn.execute('DELETE FROM users WHERE email=%s', (email,))
