from __future__ import annotations

import django
from cryptography.fernet import Fernet
from django.conf import settings

KEY_OLD = Fernet.generate_key().decode()
KEY_NEW = Fernet.generate_key().decode()

if not settings.configured:
    settings.configure(
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
        },
        INSTALLED_APPS=["demo_app"],
        FERNET_KEYS=[KEY_OLD],
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
    )
    django.setup()

import pytest
from django.db import connection


@pytest.fixture(scope="session", autouse=True)
def tables() -> None:
    from demo_app.models import Patient

    with connection.schema_editor() as editor:
        editor.create_model(Patient)
