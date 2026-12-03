from __future__ import annotations

import importlib
from io import StringIO

import pytest
from cryptography.fernet import Fernet, InvalidToken
from demo_app.models import Patient
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.models.query import QuerySet
from django.test import override_settings

from django_fernet_fields.management.commands.reencrypt_fields import Command


def raw_notes() -> dict[int, str]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT id, notes FROM demo_app_patient WHERE notes IS NOT NULL")
        return dict(cursor.fetchall())


def test_reencrypt_moves_every_row_to_the_new_key_in_batches() -> None:
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    with override_settings(FERNET_KEYS=[old]):
        Patient.objects.all().delete()
        for i in range(5):
            Patient.objects.create(name=f"p{i}", notes=f"note {i}")
        Patient.objects.create(name="null", notes=None)
    out = StringIO()
    with override_settings(FERNET_KEYS=[new, old]):
        call_command(Command(), "demo_app.Patient", batch_size=2, stdout=out)
    assert "re-encrypted 6 rows" in out.getvalue()
    new_only = Fernet(new.encode())
    for token in raw_notes().values():
        new_only.decrypt(token.encode())  # raises if any row is still under the old key
    with override_settings(FERNET_KEYS=[new]):
        notes = sorted(n for n in Patient.objects.values_list("notes", flat=True) if n)
        assert notes == [f"note {i}" for i in range(5)]
        assert Patient.objects.get(name="null").notes is None


def test_each_batch_is_read_locked_inside_the_transaction_that_writes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A batch read outside its write transaction could overwrite a concurrent write with an older value."""
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    with override_settings(FERNET_KEYS=[old]):
        Patient.objects.all().delete()
        for i in range(3):
            Patient.objects.create(name=f"p{i}", notes=f"note {i}")
    locked = []
    original = QuerySet.select_for_update

    def spy(self, *args, **kwargs):
        locked.append(self.model)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "select_for_update", spy)
    reads = []

    def record(execute, sql, params, many, context):
        if sql.lstrip().upper().startswith("SELECT") and "demo_app_patient" in sql:
            reads.append(connection.in_atomic_block)
        return execute(sql, params, many, context)

    with override_settings(FERNET_KEYS=[new, old]), connection.execute_wrapper(record):
        call_command(Command(), "demo_app.Patient", batch_size=2, stdout=StringIO())
    assert locked and set(locked) == {Patient}
    # The first SELECT is the row count; every batch read after it runs inside a transaction.
    assert len(reads) == 4 and all(reads[1:])


def test_without_reencrypt_the_old_rows_need_the_old_key() -> None:
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    with override_settings(FERNET_KEYS=[old]):
        Patient.objects.all().delete()
        Patient.objects.create(name="stale", notes="old")
    token = next(iter(raw_notes().values()))
    with pytest.raises(InvalidToken):
        Fernet(new.encode()).decrypt(token.encode())


def test_dry_run_writes_nothing() -> None:
    Patient.objects.all().delete()
    Patient.objects.create(name="dry", notes="unchanged")
    before = raw_notes()
    out = StringIO()
    call_command(Command(), "demo_app.Patient", dry_run=True, stdout=out)
    assert "1 rows" in out.getvalue() and "dry run" in out.getvalue()
    assert raw_notes() == before


@pytest.mark.parametrize("label", ["nope.Model", "not-a-label"])
def test_unknown_model_is_an_error(label: str) -> None:
    with pytest.raises(CommandError, match="unknown model"):
        call_command(Command(), label)


def test_bad_batch_size_is_an_error() -> None:
    with pytest.raises(CommandError, match="batch-size"):
        call_command(Command(), "demo_app.Patient", batch_size=0)


def test_shipped_migration_matches_the_model() -> None:
    migration = importlib.import_module("demo_app.migrations.0001_initial").Migration
    create = migration.operations[0]
    fields = dict(create.fields)
    assert create.name == "Patient"
    assert type(fields["notes"]).__name__ == "EncryptedTextField"
    assert fields["notes"].null is True
