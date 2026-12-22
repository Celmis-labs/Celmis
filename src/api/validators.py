"""Field types a request model can reuse.

``StorableText`` is a ``str`` that PostgreSQL can store and a JSON response can
carry. Two kinds of character fail one of those, and each used to end a request
in a bare 500 (``POST /api/factory/tasks``, seen on a live stand):

* NUL (U+0000). PostgreSQL refuses it in any text column (``psycopg.DataError``),
  so the INSERT failed after validation had passed. SQLite stores it, which is
  why the tests never saw it.
* A lone UTF-16 surrogate (U+D800..U+DFFF), as JSON's ``"\\ud800"`` escape
  decodes to. It cannot be encoded as UTF-8, neither into the database nor into
  the error body that names it.

Both are refused here, before any other check on the field, with the error type
``text_not_storable``. The 422 body is the app's usual one
(``src.api.main._install_validation_redaction``), and that handler never echoes
the value for this error type.

Usage::

    title: StorableText = Field(min_length=1, max_length=300)
    repo: StorableText | None = Query(default=None)
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from pydantic import BeforeValidator
from pydantic_core import PydanticCustomError

#: The pydantic error type this module raises. The validation handler keeps the
#: offending value out of the 422 body for it.
NOT_STORABLE = "text_not_storable"

_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def has_unstorable_text(value: str) -> bool:
    """True when ``value`` holds a NUL or a surrogate code point."""
    return _UNSTORABLE.search(value) is not None


def check_storable_text(value: Any) -> Any:
    """Refuse a string with a NUL or a surrogate code point; anything else passes on
    unchanged to the field's own validation (which refuses a non-string)."""
    if isinstance(value, str) and has_unstorable_text(value):
        raise PydanticCustomError(
            NOT_STORABLE,
            "Text must not contain a NUL character or an unpaired surrogate",
        )
    return value


StorableText = Annotated[str, BeforeValidator(check_storable_text)]
