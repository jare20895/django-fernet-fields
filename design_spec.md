# Design Spec: django-fernet-fields

## Product Intent
Provide encrypted Django model fields using Fernet-style symmetric encryption with clean developer ergonomics.

## Target User
- Django engineer protecting sensitive model fields
- Security-conscious team needing application-layer encryption

## V1 Outcome
Ship a small field library with encrypted text support, key configuration guidance, and migration examples.

## Outputs
- Django field library
- Example models and tests
- README guidance

## Non-Goals
- Searchable encrypted fields
- KMS integrations for every cloud
- Full key rotation automation

## Acceptance Criteria
- Fields encrypt at rest transparently
- Integration is simple in a sample Django app
- Key-handling assumptions are explicit
