"""EncryptedTextField: values are encrypted before they reach the database and decrypted when loaded.

Keys come from settings.FERNET_KEYS, a list of Fernet keys. The first key encrypts; every key can decrypt, so adding a
new key first keeps old values readable. A database can only compare the ciphertext, so anything that compares values
in SQL is refused with FieldError instead of silently giving wrong results: lookups other than isnull (in get_lookup),
and ordering, grouping, distinct() over values()/values_list(), and aggregates other than a plain Count (checked when
the query is compiled, see EncryptedCol). Decryption errors name the field and never include the ciphertext or the key.
"""

from __future__ import annotations

from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.core.exceptions import FieldError, ImproperlyConfigured
from django.db import models
from django.db.models import Count, F
from django.db.models.constants import LOOKUP_SEP
from django.db.models.expressions import Col, ExpressionWrapper, OrderBy, Ref
from django.db.models.lookups import IsNull
from django.db.models.sql.query import Query

ALLOWED_LOOKUPS = {"isnull"}


def _keys() -> list[str]:
    from django.conf import settings

    keys = getattr(settings, "FERNET_KEYS", None)
    if not keys or not isinstance(keys, (list, tuple)):
        raise ImproperlyConfigured(
            "settings.FERNET_KEYS must be a non-empty list of Fernet keys"
        )
    return list(keys)


def _cipher() -> MultiFernet:
    try:
        return MultiFernet([Fernet(key) for key in _keys()])
    except (ValueError, TypeError) as exc:
        raise ImproperlyConfigured(
            "settings.FERNET_KEYS contains a value that is not a valid Fernet key"
        ) from exc


def _encrypted_field_for_name(query: Query, name: str) -> EncryptedTextField | None:
    """The encrypted model field a query path such as "notes" or "patient__notes" ends at, if any."""
    try:
        _, field, _, _ = query.names_to_path(
            name.split(LOOKUP_SEP), query.get_meta(), fail_on_missing=False
        )
    except FieldError:
        return None
    return field if isinstance(field, EncryptedTextField) else None


def _check_expression(
    query: Query, node: Any, context: str, parent: Any = None, top_allowed: bool = False
) -> None:
    """Raise FieldError if an encrypted column is used in `node` other than in isnull or a plain Count.

    `top_allowed` is True where a bare column is harmless (a selected annotation) and False where the column itself
    would be compared (ordering, grouping, distinct).
    """
    if node is None or isinstance(node, (str, Query)):
        return
    field = None
    if isinstance(node, Col) and isinstance(node.target, EncryptedTextField):
        field = node.target
    elif type(node) is F:  # not OuterRef, which names a field of the outer query
        if node.name in query.annotations:
            _check_expression(
                query, query.annotations[node.name], context, parent, top_allowed
            )
            return
        field = _encrypted_field_for_name(query, node.name)
    if field is not None:
        if isinstance(parent, IsNull):
            return
        if isinstance(parent, Count) and not parent.distinct:
            return
        if parent is None and top_allowed:
            return
        where = f"in {type(parent).__name__}()" if parent is not None else context
        if isinstance(parent, Count):
            where = "in Count(distinct=True)"
        raise FieldError(f"{field.name} is encrypted and cannot be used {where}")
    # Wrappers that only pass a column through keep the parent of the wrapper.
    transparent = isinstance(node, (Ref, OrderBy, ExpressionWrapper))
    children = (
        node.get_source_expressions()
        if hasattr(node, "get_source_expressions")
        else getattr(node, "children", [])
    )
    for child in children:
        _check_expression(
            query,
            child,
            context,
            parent if transparent else node,
            top_allowed if transparent else False,
        )


def _check_name(query: Query, name: str, context: str) -> None:
    name = name.lstrip("-")
    if name == "?" or "." in name:
        return
    if name in query.annotations:
        _check_expression(query, query.annotations[name], context)
        return
    field = _encrypted_field_for_name(query, name)
    if field is not None:
        raise FieldError(f"{field.name} is encrypted and cannot be used {context}")


def _check_query(query: Query) -> None:
    """Refuse ordering, grouping, distinct and aggregation that would compare ciphertext in SQL."""
    for expr in query.annotations.values():
        _check_expression(query, expr, "in an annotation", top_allowed=True)
    ordering = list(query.order_by)
    if not ordering and query.default_ordering and not query.extra_order_by:
        ordering = list(query.get_meta().ordering or [])
    for item in ordering:
        if isinstance(item, str):
            _check_name(query, item, "for ordering")
        else:
            _check_expression(query, item, "for ordering")
    if isinstance(query.group_by, tuple):
        for item in query.group_by:
            if isinstance(item, str):
                _check_name(query, item, "for grouping")
            else:
                _check_expression(query, item, "for grouping")
    if query.distinct:
        for name in (*query.distinct_fields, *query.values_select):
            _check_name(query, name, "with distinct()")


class EncryptedCol(Col):
    """A column reference to an EncryptedTextField.

    Django builds ORDER BY, GROUP BY, DISTINCT and aggregate SQL without calling get_lookup, so the field cannot refuse
    them there. Every such clause compiles this column, so the whole query is checked the first time it is compiled.
    """

    def as_sql(self, compiler: Any, connection: Any) -> Any:
        if not getattr(compiler, "_fernet_fields_checked", False):
            _check_query(compiler.query)
            compiler._fernet_fields_checked = True
        return super().as_sql(compiler, connection)


class EncryptedTextField(models.TextField):
    description = "Text encrypted with Fernet"

    def get_col(self, alias: str, output_field: Any = None) -> Col:
        if alias == self.model._meta.db_table and output_field in (None, self):
            return self.cached_col
        return EncryptedCol(alias, self, output_field)

    @property
    def cached_col(self) -> Col:
        return EncryptedCol(self.model._meta.db_table, self)

    def get_prep_value(self, value: Any) -> str | None:
        value = super().get_prep_value(value)
        if value is None:
            return None
        return _cipher().encrypt(str(value).encode("utf-8")).decode("ascii")

    def from_db_value(self, value: Any, expression: Any, connection: Any) -> str | None:
        if value is None:
            return None
        try:
            return _cipher().decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError, AttributeError) as exc:
            raise ValueError(
                f"cannot decrypt {self.model.__name__}.{self.name}; check settings.FERNET_KEYS"
            ) from exc

    def get_lookup(self, lookup_name: str) -> Any:
        if lookup_name not in ALLOWED_LOOKUPS:
            raise FieldError(
                f"{self.name} is encrypted and cannot be searched or ordered with {lookup_name!r}"
            )
        return super().get_lookup(lookup_name)


def rotate_key_list(current: list[str], new_key: str) -> list[str]:
    """Put a new key first. Existing values keep decrypting; re-save rows to move them to the new key."""
    Fernet(new_key)
    return [new_key] + [key for key in current if key != new_key]
