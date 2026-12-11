"""Initialize Firebase Admin using credentials supplied by Render."""

import json
import os

import firebase_admin
from firebase_admin import auth, credentials, firestore

try:
    firebase_app = firebase_admin.get_app()
except ValueError:
    raw_credentials = os.environ.get("FIREBASE_CREDENTIALS")
    if not raw_credentials:
        raise RuntimeError("Set FIREBASE_CREDENTIALS in your hosting environment.")

    cred = credentials.Certificate(json.loads(raw_credentials))
    firebase_app = firebase_admin.initialize_app(cred)

db = firestore.client(app=firebase_app)
