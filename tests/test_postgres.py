import os
import unittest
from datetime import datetime
from uuid import uuid4

@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'),'Requires disposable PostgreSQL TEST_DATABASE_URL')
class PostgresTest(unittest.TestCase):
    def test_booking_constraints_and_account(self):
        import psycopg
        from database import init_db, connect, add_booking, list_bookings
        from accounts import _new_code, redeem_code, authenticate
        old = os.environ.get('DATABASE_URL')
        os.environ['DATABASE_URL'] = os.environ['TEST_DATABASE_URL']
        email = str(uuid4())+'@example.test'
        equipment = 'test-'+str(uuid4())
        try:
            init_db()
            with connect() as conn:
                conn.execute('INSERT INTO users(email,lab) VALUES (%s,%s)',(email,'Unassigned'))
                code = _new_code(conn,email)
            self.assertTrue(redeem_code(email,code,'a test password 1234'))
            self.assertFalse(redeem_code(email,code,'a test password 1234'))
            self.assertTrue(authenticate(email,'a test password 1234'))
            user={'email':email,'lab':'Unassigned','role':'member'}
            a,b,c = (datetime(2026,12,10,h) for h in [9,10,11])
            add_booking(user,'Test',equipment,'',a,b)
            with self.assertRaises(psycopg.errors.ExclusionViolation): add_booking(user,'Test',equipment,'',a,b)
            add_booking(user,'Test',equipment,'',b,c)
            self.assertEqual(len(list_bookings(user,equipment)),2)
        finally:
            try:
                with connect() as conn:
                    conn.execute('DELETE FROM bookings WHERE email=%s',(email,))
                    conn.execute('DELETE FROM users WHERE email=%s',(email,))
            finally:
                if old is None: os.environ.pop('DATABASE_URL',None)
                else: os.environ['DATABASE_URL']=old
