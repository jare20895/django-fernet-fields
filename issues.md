# Issues

- [ ] Only SQLite has been exercised; PostgreSQL/MySQL are untested. In particular the row locking in `reencrypt_fields` (`select_for_update()`) is a no-op on SQLite and has not been seen to work on a database with row locks.
- [ ] `union()`, `intersection()` and `difference()` are not checked; without `all=True` they deduplicate on ciphertext.
- [ ] Tokens are not bound to their row or column, so a token copied to another row decrypts there. Fixing this needs a token format with associated data, which Fernet does not have.
- [ ] Without the key, `NULL`-ness, approximate length (to 16 bytes) and encryption time of each value are visible.
