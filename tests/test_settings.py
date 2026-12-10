import unittest
from datetime import date, datetime
from settings import SLOTS, EQUIPMENT_LIST, parse_time, normalize_email, infer_lab

class SettingsTest(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(len(EQUIPMENT_LIST),10)
        self.assertEqual(len(SLOTS['IncuCyte']),6)
        self.assertEqual(len(SLOTS['Fume Hood']),2)
    def test_parse_noon(self):
        self.assertEqual(parse_time(date(2026,12,10),'12:00 PM'),datetime(2026,12,10,12))
        self.assertEqual(parse_time('2026-12-10','12:00 AM'),datetime(2026,12,10))
    def test_invalid_time(self):
        with self.assertRaises(ValueError): parse_time('2026-12-10','25:99 PM')
    def test_email(self):
        self.assertEqual(normalize_email(' USER@BUFFALO.EDU '),'user@buffalo.edu')
        self.assertEqual(infer_lab('user@buffalo.edu'),'Adelaiye-Ogala Lab')
        self.assertEqual(infer_lab('user@example.com'),'Unassigned')
        with self.assertRaises(ValueError): normalize_email('a b@example.com')
