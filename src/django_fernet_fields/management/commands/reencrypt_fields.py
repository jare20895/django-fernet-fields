"""Re-save encrypted fields so every row is encrypted with the current first key.

Usage: python manage.py reencrypt_fields app_label.Model [--batch-size 500] [--dry-run]

Run this after putting a new key first in settings.FERNET_KEYS (see rotate_key_list). Once it
finishes, the old key can be removed from the list. Only EncryptedTextField columns are written,
and rows are processed in primary-key order in batches. Each batch is read with select_for_update() and
written back in the same transaction.
"""

from __future__ import annotations

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from django_fernet_fields.fields import EncryptedTextField


class Command(BaseCommand):
    help = "Re-encrypt EncryptedTextField values with the first key in settings.FERNET_KEYS."

    def add_arguments(self, parser):
        parser.add_argument("models", nargs="+", help="Models as app_label.ModelName")
        parser.add_argument("--batch-size", type=int, default=500)
        parser.add_argument("--dry-run", action="store_true", help="Count rows only")

    def handle(self, *args, models, batch_size, dry_run, **options):
        if batch_size < 1:
            raise CommandError("--batch-size must be at least 1")
        for label in models:
            try:
                model = apps.get_model(label)
            except (LookupError, ValueError) as exc:
                raise CommandError(f"unknown model {label!r}") from exc
            fields = [
                f.name
                for f in model._meta.concrete_fields
                if isinstance(f, EncryptedTextField)
            ]
            if not fields:
                raise CommandError(f"{label} has no EncryptedTextField")
            total = model._default_manager.count()
            if dry_run:
                self.stdout.write(
                    f"{label}: {total} rows, fields {', '.join(fields)} (dry run)"
                )
                continue
            done = 0
            last_pk = None
            manager = model._default_manager
            while True:
                with transaction.atomic():
                    # Read and write each batch in one transaction, locking the rows (on backends that
                    # support SELECT ... FOR UPDATE) so a concurrent write is not overwritten with an
                    # older value.
                    qs = manager.select_for_update().order_by("pk")
                    if last_pk is not None:
                        qs = qs.filter(pk__gt=last_pk)
                    batch = list(qs[:batch_size])
                    if not batch:
                        break
                    manager.bulk_update(batch, fields)
                done += len(batch)
                last_pk = batch[-1].pk
            self.stdout.write(
                f"{label}: re-encrypted {done} rows ({', '.join(fields)})"
            )
