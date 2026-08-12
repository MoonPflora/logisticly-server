import os
import firebase_admin
from firebase_admin import credentials, auth

FIREBASE_CREDENTIALS = os.getenv("FIREBASE_CREDENTIALS")
if not FIREBASE_CREDENTIALS:
    raise RuntimeError(
        "FIREBASE_CREDENTIALS environment variable must be set to the path "
        "of your Firebase service-account JSON file"
    )

cred = credentials.Certificate(FIREBASE_CREDENTIALS)
firebase_admin.initialize_app(cred)
