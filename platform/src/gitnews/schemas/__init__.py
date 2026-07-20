"""Public JSON Schema loading and validation.

The ``schema/`` directory at the repository root is the *public contract*. Nothing in the
platform may publish a record that does not validate against it (dev guide §16.3 step 4:
"validate all schemas" -- and §26.2: "zero invalid-schema commits").

Schema location is resolved in this order so the ``platform/`` subtree stays extractable
into ``git-news-platform`` without an import rewrite (ADR-0001):

1. ``$GITNEWS_SCHEMA_DIR``
2. ``<repo root>/schema`` -- the in-repo layout
3. ``<platform>/schema``  -- the layout after extraction
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

__all__ = [
    "SCHEMA_VERSION",
    "SchemaNotFound",
    "SchemaValidationError",
    "schema_dir",
    "load_schema",
    "validator_for",
    "validate",
    "validate_or_raise",
    "iter_schema_names",
]

#: Frozen public schema version. Bumping this is a governance act (dev guide §8.6).
SCHEMA_VERSION = "0.1.0"

_PLATFORM_DIR = Path(__file__).resolve().parents[3]
_REPO_ROOT = _PLATFORM_DIR.parent


class SchemaNotFound(FileNotFoundError):
    """Raised when a named schema cannot be resolved on disk."""


class SchemaValidationError(ValueError):
    """Raised when a record fails validation against its public schema.

    Carries every error rather than only the first, so a failed publication build
    reports the complete problem instead of one symptom at a time.
    """

    def __init__(self, schema_name: str, errors: list[ValidationError]) -> None:
        self.schema_name = schema_name
        self.errors = errors
        detail = "\n".join(
            f"  - {'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
            for e in errors
        )
        super().__init__(f"{schema_name}: {len(errors)} validation error(s)\n{detail}")


@functools.cache
def schema_dir() -> Path:
    """Resolve the directory holding the public schemas."""
    override = os.environ.get("GITNEWS_SCHEMA_DIR")
    candidates = [Path(override)] if override else []
    candidates += [_REPO_ROOT / "schema", _PLATFORM_DIR / "schema"]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    raise SchemaNotFound(
        "Could not locate the public schema directory. Tried: "
        + ", ".join(str(c) for c in candidates)
    )


def _schema_path(name: str) -> Path:
    if name.endswith(".json"):
        filename = name
    else:
        filename = f"{name}.schema.json"
    path = schema_dir() / filename
    if not path.is_file():
        raise SchemaNotFound(f"No such schema: {path}")
    return path


@functools.cache
def load_schema(name: str) -> dict[str, Any]:
    """Load a schema by short name (``"event"``) or filename (``"event.schema.json"``)."""
    return json.loads(_schema_path(name).read_text(encoding="utf-8"))


@functools.cache
def _registry() -> Any:
    """Build a referencing registry over every schema so ``$ref`` resolves offline.

    Resolution is strictly local: no network retrieval is ever attempted, which keeps
    validation hermetic and side-effect free in tests and in the publication transaction.
    """
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    resources = []
    for path in sorted(schema_dir().glob("*.json")):
        contents = json.loads(path.read_text(encoding="utf-8"))
        # `default_specification` must be a referencing Specification, not a meta-schema
        # document: Resource.from_contents calls `.detect()` on it unconditionally.
        resource = Resource.from_contents(contents, default_specification=DRAFT202012)
        # Register under both the declared $id and the bare filename, so schemas may
        # reference each other either way without coordination.
        if "$id" in contents:
            resources.append((contents["$id"], resource))
        resources.append((path.name, resource))
    return Registry().with_resources(resources)


@functools.cache
def validator_for(name: str) -> Draft202012Validator:
    """Return a cached validator for the named schema."""
    return Draft202012Validator(load_schema(name), registry=_registry())


def validate(record: Any, schema_name: str) -> list[ValidationError]:
    """Validate ``record``; return all errors, sorted for deterministic reporting."""
    errors = list(validator_for(schema_name).iter_errors(record))
    errors.sort(key=lambda e: (list(map(str, e.absolute_path)), e.message))
    return errors


def validate_or_raise(record: Any, schema_name: str) -> None:
    """Validate ``record``, raising :class:`SchemaValidationError` on any failure."""
    errors = validate(record, schema_name)
    if errors:
        raise SchemaValidationError(schema_name, errors)


def iter_schema_names() -> list[str]:
    """Every public schema short name, sorted."""
    return sorted(p.name.split(".")[0] for p in schema_dir().glob("*.schema.json"))
