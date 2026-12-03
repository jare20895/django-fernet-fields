# Validation

Latest run: 2026-12-03, from a copy of the project folder on Linux with Python 3.13.18, Django 6.1.4, cryptography 51.0.0, pytest 9.2.0 and ruff 0.17.6, using the release command (fresh virtualenv, `pip install -e ".[dev]"`, `pytest -q`, `ruff check src tests`). Earlier runs are recorded below.

## Commands Run (2026-12-03)

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -q -e ".[dev]" && pytest -q && ruff check src tests
ruff check src tests examples
ruff format --check src tests examples
PYTHONPATH=src:examples python -m pytest -q -p no:cacheprovider   # once per version-matrix virtualenv
```

## Output Produced (2026-12-03)

```
$ pytest -q
.............................                                            [100%]
29 passed in 0.14s
$ ruff check src tests
All checks passed!
$ ruff check src tests examples
All checks passed!
$ ruff format --check src tests examples
15 files already formatted
```

Version matrix, each in its own virtualenv:

```
Django 4.2.30 crypto 42.0.0 Python 3.11.3  -> 29 passed in 0.27s
Django 5.0.14 crypto 51.0.0 Python 3.12.3  -> 29 passed in 0.24s
Django 5.1.15 crypto 51.0.0 Python 3.12.3  -> 29 passed in 0.19s
Django 5.2.9  crypto 51.0.0 Python 3.12.3  -> 29 passed in 0.16s
Django 6.0.10 crypto 51.0.0 Python 3.12.3  -> 29 passed in 0.15s
Django 6.1.4  crypto 51.0.0 Python 3.13.18 -> 29 passed in 0.14s
```

The 29 tests: 21 in `tests/test_fields.py` (round trip with ciphertext at rest, `None`, refused value lookups with `isnull` working, wrong key, rotation, configuration errors, `rotate_key_list`, 7 refused orderings, 6 refused distinct/grouping/aggregate queries, and one test that queries not comparing ciphertext still work) and 8 in `tests/test_reencrypt_command.py` (batched re-encryption, each batch read with `select_for_update()` inside its write transaction, old rows needing the old key, dry run, two unknown-model errors, bad batch size, shipped migration matching the model). The 14 new tests fail on the previous code (14 failed, 15 passed).

Demo project (SQLite file, two generated keys K1, K2):

```
$ FERNET_KEYS=$K1 python examples/manage.py migrate
  Applying demo_app.0001_initial... OK
$ FERNET_KEYS=$K1 python examples/manage.py shell -c "...create(name='a', notes='allergic to penicillin')..."
loaded: allergic to penicillin
$ sqlite3: select id, name, notes from demo_app_patient
[(1, 'a', 'gAAAAABrEZr_XMvr_p-aXHB6NJYdsooahhs4ghEveLlgl5BpYOXNvVp2jy0HLPfJavOGzAzm3nuN9zXMntUFshKiXaOwpVlaunSO2KIHcBmtDNgbz1zncgc=')]
$ ...filter(notes='allergic to penicillin').count()
django.core.exceptions.FieldError: notes is encrypted and cannot be searched or ordered with 'exact'
$ ...list(Patient.objects.order_by('notes'))
django.core.exceptions.FieldError: notes is encrypted and cannot be used for ordering
$ ...Patient.objects.values('notes').distinct().count()
django.core.exceptions.FieldError: notes is encrypted and cannot be used with distinct()
$ FERNET_KEYS=$K2,$K1 python examples/manage.py reencrypt_fields demo_app.Patient --dry-run
demo_app.Patient: 1 rows, fields notes (dry run)
$ FERNET_KEYS=$K2,$K1 python examples/manage.py reencrypt_fields demo_app.Patient --batch-size 500
demo_app.Patient: re-encrypted 1 rows (notes)
$ FERNET_KEYS=$K2 python examples/manage.py shell -c "...print([p.notes ...])"
['allergic to penicillin']
$ FERNET_KEYS=$K1 python examples/manage.py shell -c "...print([p.notes ...])"
ValueError: cannot decrypt Patient.notes; check settings.FERNET_KEYS
$ python examples/manage.py reencrypt_fields nope.Model
CommandError: unknown model 'nope.Model'      (exit 1)
```

## Bugs fixed before release (2026-12-03)

- **Ordering, grouping, `distinct()` and aggregates on the field ran on ciphertext.** The README and module docstring said ordering was refused, but Django builds ORDER BY, GROUP BY, DISTINCT and aggregate SQL without calling `get_lookup`. Reproduced on SQLite: `order_by("notes")` over b, a, c, a, d returned a, b, d, a, c; `values("notes").distinct().count()` returned 5 for 4 distinct values; `values("notes").annotate(Count("id"))` gave five groups of 1; `Count("notes", distinct=True)` returned 5; `Max("notes")` returned whichever plaintext had the largest token. Fix: the field's column reference (`EncryptedCol`, returned by `get_col`) checks the whole query the first time it is compiled, and raises `FieldError` for ordering (including `Meta.ordering`, `latest()`, annotation aliases, and expressions such as `Lower("notes")`), explicit grouping, `distinct()` over `values()`/`values_list()` or `distinct(field)`, and any function or aggregate over the field except a plain `Count`. `isnull` conditions, selecting the field, `Count("notes")`, and `distinct()` over whole rows still work.
- **`reencrypt_fields` could overwrite a concurrent write with an older value.** Each batch was read before its transaction opened and without row locks. The read now happens inside the batch's transaction with `select_for_update()`. On SQLite this is a no-op (SQLite locks the whole database for writes); row locking on PostgreSQL/MySQL is not yet exercised.

## Earlier runs

First run: Python 3.12, Django 6.1.2, cryptography 50.0.2, pytest 8, ruff 0.5; `pytest -q`: `7 passed`; `ruff check`: `All checks passed!`; the installed package imported as version 0.1.0 in a fresh virtualenv.

### Bugs found during validation

- **A null value broke the test and the model.** `EncryptedTextField` was not nullable, so storing `None` failed the database's NOT NULL constraint. The model now declares `null=True, blank=True`, and the test creates its own null row instead of depending on another test.
- **A lookup test depended on test order.** The null-lookup assertion counted rows created by another test. It now creates its own row.

### Why the output is correct

- The stored value starts with `gAAAA`, the Fernet token prefix, and contains none of the plaintext words.
- After a new key is added first, the old token decrypts because `MultiFernet` tries every key; after only the new key is left, the old token fails, which is the rotation procedure's intended end state.
- The wrong-key error names the setting only, so it does not reveal the ciphertext or the key.

### Version matrix, demo project, and rotation command (2026-11-24)

Added `reencrypt_fields` management command, a runnable demo project, a migration, and `tests/test_reencrypt_command.py` (7 tests).

```
$ .venv/bin/pytest -q            # Python 3.13, Django 6.1.3, cryptography 50.0.2
14 passed in 0.06s
$ ruff check src tests examples
All checks passed!
$ ruff format --check src tests examples
15 files already formatted
```

Version matrix (each in its own virtualenv, `PYTHONPATH=src:examples python -m pytest -q`):

```
Django 4.2.30 crypto 42.0.0 (Python 3.11) -> 14 passed
Django 5.0.14 crypto 50.0.2 (Python 3.12) -> 14 passed
Django 5.1.15 crypto 50.0.2 (Python 3.12) -> 14 passed
Django 6.0.10 crypto 50.0.2 (Python 3.12) -> 14 passed
Django 6.1.3  crypto 50.0.2 (Python 3.13) -> 14 passed
```

Demo project run (SQLite file, two generated keys K1, K2):

```
$ FERNET_KEYS=$K1 python examples/manage.py migrate
  Applying demo_app.0001_initial... OK
$ python examples/manage.py shell -c "...create(name='a', notes='allergic to penicillin')..."
loaded: allergic to penicillin
$ sqlite3: select id, substr(notes,1,20) from demo_app_patient
[(1, 'gAAAAABrBhtNcLUbKpBK'), (2, 'gAAAAABrBhtNX01tYPIF')]
$ FERNET_KEYS=$K2,$K1 python examples/manage.py reencrypt_fields demo_app.Patient --dry-run
demo_app.Patient: 2 rows, fields notes (dry run)
$ FERNET_KEYS=$K2,$K1 python examples/manage.py reencrypt_fields demo_app.Patient --batch-size 1
demo_app.Patient: re-encrypted 2 rows (notes)
$ FERNET_KEYS=$K2 python examples/manage.py shell -c "...print([p.notes ...])"
after removing old key: ['allergic to penicillin', 'x']
$ python examples/manage.py reencrypt_fields nope.Model
CommandError: unknown model 'nope.Model'      (exit 1)
```

## Not Verified

- Real database backends beyond SQLite, including row locking in `reencrypt_fields`.
- cryptography versions between 42.0.0 and 51.0.0 individually.
