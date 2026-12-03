"""Minimal settings for the runnable demo project. Not for production."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Demo only. Real projects load keys from a secret store or the environment.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "demo-only-not-secret")
DEBUG = True
ALLOWED_HOSTS: list[str] = []

INSTALLED_APPS = ["django_fernet_fields", "demo_app"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("DEMO_DB", str(BASE_DIR / "demo.sqlite3")),
    }
}

# Comma-separated Fernet keys; the first encrypts, all decrypt.
# Generate one with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
FERNET_KEYS = [k for k in os.environ.get("FERNET_KEYS", "").split(",") if k]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
