# ADR-0002: Python 3.12 with a minimal dependency set, and no Pydantic

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

Guide §6.1 fixes the implementation language. The open questions are the version floor and how much
of the record-handling problem to solve with libraries.

Python 3.12 gives what this build actually uses: `datetime.UTC` (so UTC handling is not an import
dance), `tomllib` in the standard library, and error messages good enough that a schema-validation
stack trace is readable. It is widely packaged and has years of security support remaining. Nothing
here needs 3.13.

The dependency question is more consequential, because a public data pipeline that ingests hostile
third-party content (guide §24) has a supply chain that is part of its attack surface. Every
dependency is code that runs against attacker-influenced input.

The tempting dependency is **Pydantic**. It is the default choice for record modelling in modern
Python, it gives editor completion and static typing on record shapes, and it validates. That is
exactly why it needs an argument rather than an assumption.

The problem is that `schema/*.json` is not an implementation detail. It is **the public contract**:
semver'd at 0.1.0, referenced by `$schema` in every published event, validated in CI against
`schema/examples/`, and the thing third parties write their own validators against. Adding Pydantic
models over it creates a second definition of the same shapes, and then:

- **Which one is authoritative?** If the models are hand-maintained, they drift on the first schema
  edit that misses one. If they are generated from the schema, there is a regeneration step that can
  be skipped, and a drift window whenever it is.
- **The two disagree in ways that fail open.** Pydantic coerces (`"5"` → `5`, `"true"` → `True`) and
  by default tolerates unknown fields. JSON Schema with `additionalProperties: false` and
  `"type": "integer"` does not. So a record a Pydantic model happily accepts can be **invalid under
  the public schema** — meaning our tests pass and consumers' validators reject our output. The
  failure lands entirely on the consumer, which is the worst possible place for it.
- **The validation gate must be the thing consumers run.** Anything else is testing a different
  system than the one we ship.

## Decision

- **Python 3.12.** Interpreter pinned in the venv; `requires-python = ">=3.12"`.
- **Runtime dependencies: `jsonschema` (+ `referencing`), `typer`, `defusedxml`.** Test dependency:
  `pytest`. Nothing else.
- **No Pydantic, and no second model layer of any kind.** Records cross module boundaries as plain
  `dict[str, Any]` and are validated against the public JSON Schema at every boundary that matters:
  store load, publisher input, and pre-commit gate. The schema is the single source of truth.

Each dependency earns its place:

| Dependency | Why it cannot be dropped |
|---|---|
| `jsonschema` | Runs the *public* contract. Hand-rolling validation would produce a validator that disagrees with consumers' — the exact failure Pydantic was rejected for. |
| `referencing` | `jsonschema`'s `$ref` resolver; required for `common.defs.json` to be a real single source of truth rather than copy-paste. |
| `typer` | The CLI is a §35.8 deliverable (a consumer that reconstructs changes from the diff). `argparse` would work; `typer` is small, typed, and stdlib-adjacent enough to be a fair trade. |
| `defusedxml` | Added deliberately as a **security** control, not a convenience. RSS/Atom is attacker-controlled XML; `xml.etree` is vulnerable to entity-expansion and external-entity attacks (guide §24). This is the one dependency whose entire job is to make the build safer. |

## Consequences

- **No static typing on record shapes.** A typo in a field name is not caught by a type checker; it
  is caught by the validator at the boundary, at runtime, in a test. That is a genuine ergonomic
  loss and the real price of this decision. It is mitigated by validating aggressively and early —
  a record that reaches the publisher has already been validated — but it is not eliminated.
- If typed access becomes worth it, the right answer is `TypedDict` **generated from the schema**. A
  `TypedDict` is a type hint with no runtime behaviour, so it *cannot* disagree with the schema at
  runtime. It has no coercion and no independent validation. That property is what makes it
  acceptable where Pydantic is not.
- A small dependency set means a small audit surface and a fast, offline, hermetic test run. No
  network in any test (guide §24) is achievable because nothing in the set wants it.
- Python 3.12 excludes anyone on 3.11. Acceptable: the platform is not a library consumers import.
  The SDKs are separate artifacts.
- `defusedxml` in the runtime set means the security posture is visible in `pyproject.toml`. Someone
  removing it has to remove it on purpose.

## Alternatives considered

- **Pydantic v2 for records.** Rejected above. The short form: two sources of truth for a published
  contract, where the second one is more permissive than the first.
- **`msgspec`.** Fast, and it can validate. Rejected for the same two-definitions reason, plus it
  introduces its own schema dialect alongside JSON Schema.
- **`attrs` / stdlib dataclasses for records.** Rejected for *published record shapes* (same drift
  problem, milder). Used freely for internal, non-published values (feature vectors, config), where
  there is no public contract to contradict.
- **Hand-rolled validation, no `jsonschema`.** Rejected: our validator would diverge from the one
  consumers run, and divergence would be invisible until a consumer reported it.
- **A compiled language (Rust/Go).** Rejected: guide §6.1, and Python's JSON Schema tooling is what
  the contract actually needs. Nothing here is CPU-bound.
- **Adding `orjson` for canonical serialization.** Rejected: stdlib `json` with `sort_keys=True` and
  `indent=2` already produces the required bytes (ADR-0005), and serialization is not the bottleneck.
  A faster serializer with subtly different float formatting would be an active determinism risk.

## Revisit when

Python 3.12 approaches end of security support; or when a measured need (streaming ingestion at
scale, a typed public SDK) makes a model layer pay for itself — at which point it must be
**generated from the JSON Schema**, never authored beside it.
