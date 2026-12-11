import unittest
from firebase_passwords import decode64, pack_hash, verify_legacy

# Public synthetic example: https://github.com/firebase/scrypt#password-hashing
SIGNER = 'jxspr8Ki0RYycVU8zykbdLGjFQ3McFUH0uiiTvC8pVMXAn210wjLNmdZJzxUECKbm0QsEmYUSDzZvpjeJ9WmXA=='
SALT = '42xEC+ixf3L2lw=='
HASH = 'lSrfV15cpx95/sZS2W9c9Kp6i/LVgQNDNC/qzrCnh1SAyZvqmZqAjTdn3aoItz+VHjoZilo78198JAdRuid5lQ=='
PASSWORD = 'user1password'

class FirebasePasswordTest(unittest.TestCase):
    def test_public_vector(self):
        config = (decode64(SIGNER), decode64('Bw=='), 8, 14)
        stored = pack_hash(HASH, SALT)
        self.assertTrue(verify_legacy(stored, PASSWORD, config))
        self.assertFalse(verify_legacy(stored, 'wrong password', config))

    def test_invalid_hash(self):
        self.assertFalse(verify_legacy('not-a-hash', PASSWORD, (b'key', b'', 8, 14)))
        self.assertFalse(verify_legacy('$firebase-scrypt$!$!', PASSWORD, (b'key', b'', 8, 14)))
