from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from demo_app.models import Patient
from django.core.exceptions import FieldError, ImproperlyConfigured
from django.db import connection
from django.db.models import Count, F, Max, Min, Q
from django.db.models.functions import Lower
from django.test import override_settings

from django_fernet_fields import rotate_key_list


def stored_value(pk: int) -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT notes FROM demo_app_patient WHERE id = %s", [pk])
        return cursor.fetchone()[0]


def test_values_round_trip_and_are_ciphertext_in_the_database() -> None:
    patient = Patient.objects.create(name="round-trip", notes="blood pressure 120/80")
    assert Patient.objects.get(pk=patient.pk).notes == "blood pressure 120/80"
    raw = stored_value(patient.pk)
    assert raw.startswith("gAAAA")
    assert "blood" not in raw


def test_none_stays_none() -> None:
    patient = Patient.objects.create(name="empty", notes=None)
    assert Patient.objects.get(pk=patient.pk).notes is None


def test_the_field_cannot_be_searched_or_ordered_by_value() -> None:
    with pytest.raises(FieldError, match="cannot be searched"):
        Patient.objects.filter(notes="anything").count()
    Patient.objects.create(name="null-row", notes=None)
    assert Patient.objects.filter(notes__isnull=True, name="null-row").count() == 1


def test_a_key_that_cannot_decrypt_fails_without_showing_the_ciphertext() -> None:
    patient = Patient.objects.create(name="wrong-key", notes="secret note")
    other = Fernet.generate_key().decode()
    with override_settings(FERNET_KEYS=[other]), pytest.raises(ValueError) as caught:
        _ = Patient.objects.get(pk=patient.pk).notes
    message = str(caught.value)
    assert "check settings.FERNET_KEYS" in message
    assert stored_value(patient.pk) not in message
    assert other not in message


def test_key_rotation_keeps_old_values_readable_after_a_new_key_is_added_first() -> (
    None
):
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    with override_settings(FERNET_KEYS=[old]):
        patient = Patient.objects.create(
            name="rotation", notes="written under the old key"
        )
    with override_settings(FERNET_KEYS=rotate_key_list([old], new)):
        assert Patient.objects.get(pk=patient.pk).notes == "written under the old key"
    with override_settings(FERNET_KEYS=[new]), pytest.raises(ValueError):
        _ = Patient.objects.get(pk=patient.pk).notes


def test_missing_or_invalid_keys_are_a_configuration_error() -> None:
    with (
        override_settings(FERNET_KEYS=[]),
        pytest.raises(ImproperlyConfigured, match="non-empty list"),
    ):
        Patient.objects.create(name="no-keys", notes="x")
    with (
        override_settings(FERNET_KEYS=["not-a-key"]),
        pytest.raises(ImproperlyConfigured, match="not a valid Fernet key"),
    ):
        Patient.objects.create(name="bad-key", notes="x")


def test_rotate_key_list_puts_the_new_key_first_and_rejects_bad_keys() -> None:
    a, b = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    assert rotate_key_list([a], b) == [b, a]
    assert rotate_key_list([a, b], a) == [a, b]
    with pytest.raises(ValueError):
        rotate_key_list([a], "nope")


def make_rows(*notes: str | None) -> None:
    Patient.objects.all().delete()
    for i, note in enumerate(notes):
        Patient.objects.create(name=f"row{i}", notes=note)


@pytest.mark.parametrize(
    ("query", "message"),
    [
        (lambda: list(Patient.objects.order_by("notes")), "for ordering"),
        (lambda: list(Patient.objects.order_by("-notes")), "for ordering"),
        (lambda: list(Patient.objects.order_by(F("notes").desc())), "for ordering"),
        (lambda: list(Patient.objects.order_by(Lower("notes"))), "in Lower()"),
        (
            lambda: list(Patient.objects.values_list("notes").order_by("notes")),
            "for ordering",
        ),
        (
            lambda: list(Patient.objects.annotate(n=F("notes")).order_by("n")),
            "for ordering",
        ),
        (lambda: Patient.objects.latest("notes"), "for ordering"),
    ],
)
def test_ordering_on_the_field_is_refused(query, message) -> None:
    make_rows("b", "a", "c")
    with pytest.raises(
        FieldError, match=f"notes is encrypted and cannot be used {message}"
    ):
        query()


@pytest.mark.parametrize(
    ("query", "message"),
    [
        (lambda: Patient.objects.values("notes").distinct().count(), "with distinct"),
        (
            lambda: list(Patient.objects.values_list("notes", flat=True).distinct()),
            "with distinct",
        ),
        (
            lambda: list(Patient.objects.values("notes").annotate(c=Count("id"))),
            "for grouping",
        ),
        (lambda: Patient.objects.aggregate(m=Max("notes")), r"in Max\(\)"),
        (
            lambda: list(Patient.objects.values("name").annotate(m=Min("notes"))),
            r"in Min\(\)",
        ),
        (
            lambda: Patient.objects.aggregate(c=Count("notes", distinct=True)),
            r"in Count\(distinct=True\)",
        ),
    ],
)
def test_distinct_grouping_and_aggregates_on_the_field_are_refused(
    query, message
) -> None:
    make_rows("same", "same", "other")
    with pytest.raises(
        FieldError, match=f"notes is encrypted and cannot be used {message}"
    ):
        query()


def test_queries_that_do_not_compare_the_ciphertext_still_work() -> None:
    make_rows("same", "same", None)
    assert [p.notes for p in Patient.objects.order_by("pk")] == ["same", "same", None]
    assert Patient.objects.aggregate(c=Count("notes"))["c"] == 2
    assert (
        Patient.objects.aggregate(c=Count("id", filter=Q(notes__isnull=True)))["c"] == 1
    )
    assert Patient.objects.distinct().count() == 3
    annotated = Patient.objects.annotate(n=F("notes")).order_by("pk")
    assert [p.n for p in annotated] == ["same", "same", None]
    counts = Patient.objects.values("name").annotate(c=Count("notes")).order_by("name")
    assert [row["c"] for row in counts] == [1, 1, 0]
