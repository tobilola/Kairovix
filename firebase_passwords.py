"""Compatibility with Firebase's modified SCRYPT hashes; no Firebase SDK needed."""
import base64
import hashlib
import hmac
import os
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PREFIX = '$firebase-scrypt$'


def decode64(value):
    if not isinstance(value, str):
        raise ValueError('Expected Base64 string')
    return base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)


def pack_hash(password_hash, salt):
    raw_hash, raw_salt = decode64(password_hash), decode64(salt)
    if not raw_hash or not raw_salt:
        raise ValueError('Missing Firebase password hash or salt')
    return PREFIX + base64.b64encode(raw_salt).decode('ascii') + '$' + base64.b64encode(raw_hash).decode('ascii')


def parameters():
    try:
        key = decode64(os.environ['FIREBASE_SCRYPT_SIGNER_KEY'])
        separator = decode64(os.environ['FIREBASE_SCRYPT_SALT_SEPARATOR'])
        rounds = int(os.environ['FIREBASE_SCRYPT_ROUNDS'])
        memory = int(os.environ['FIREBASE_SCRYPT_MEM_COST'])
        # Bound resource use. Review unusual configurations before enabling them.
        if not key or len(key) > 1024 or not 1 <= rounds <= 8 or not 1 <= memory <= 16:
            raise ValueError('Unsupported Firebase SCRYPT parameters')
        if 128 * rounds * (1 << memory) > 64 * 1024 * 1024:
            raise ValueError('Firebase SCRYPT exceeds configured memory bound')
        return key, separator, rounds, memory
    except (KeyError, ValueError) as exc:
        raise RuntimeError('Firebase SCRYPT configuration missing or invalid; contact the administrator.') from None


def verify_legacy(stored, password, config=None):
    if not isinstance(stored, str) or not stored.startswith(PREFIX):
        return False
    try:
        salt, expected = map(decode64, stored[len(PREFIX):].split('$'))
    except (ValueError, TypeError):
        return False
    key, separator, rounds, memory = parameters() if config is None else config
    if not salt or len(expected) != len(key):
        return False
    derived = hashlib.scrypt(password.encode('utf-8'), salt=salt + separator,
                             n=1 << memory, r=rounds, p=1, dklen=32,
                             maxmem=96 * 1024 * 1024)
    encryptor = Cipher(algorithms.AES(derived), modes.CTR(bytes(16))).encryptor()
    actual = encryptor.update(key) + encryptor.finalize()
    return hmac.compare_digest(actual, expected)
