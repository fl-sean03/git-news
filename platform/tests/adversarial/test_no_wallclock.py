"""The determinism guarantee, mechanically enforced (guide §24, BUILD_PLAN 2.3).

*"``datetime.now()`` inside publisher or renderer code is a test-enforced violation
(``tests/adversarial/test_no_wallclock.py`` greps the AST)."* This is that test, and the
promise is specific enough that a weaker implementation would be a broken promise: the
source is parsed, not grepped, so a call is caught however it is spelled and a mention
inside a docstring is not.

Time and entropy are **inputs**. Every one of them enters through
:class:`~gitnews.publisher.context.BuildContext` or through a function argument. The instant
one is read from the process instead, two builds of one database snapshot stop being
byte-identical, and the Phase 1 exit gate is stated in exactly those terms.

Scope is **every package under** ``src/gitnews`` -- listed explicitly in
:data:`GUARDED_PACKAGES` so the list is reviewable, and cross-checked against the directory
tree by :func:`test_the_guard_is_pointed_at_real_files` so a new package cannot appear
unguarded. ``core`` is included, and the point is not that entropy may never exist but that
it may never be *reached* from the publication path. Entropy therefore has exactly one
declared home -- ``core/ids.py`` -- recorded in :data:`ENTROPY_ALLOWLIST` and pinned from
both directions: :func:`test_entropy_has_exactly_one_declared_site` asserts no second site
can appear, and :func:`test_the_publication_path_never_reaches_the_entropy_api` asserts no
guarded module calls it.

Spelling does not help an offender. :func:`violations` resolves import aliases before
matching, so ``from datetime import datetime as _DT; _DT.now()`` and
``import time as _t; _t.time`` are the same fact as ``datetime.now()`` and ``time.time``;
it flags attribute *reads* as well as calls, and ``getattr(obj, "now")`` alongside
``obj.now``. Every spelling this file claims to catch is enumerated in :data:`MUST_CATCH`
and re-injected into real module text by
:func:`test_the_guard_catches_every_bypass_in_real_module_text`, so a regression in the
matcher fails loudly instead of reporting a reassuring zero.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final, Iterable, NamedTuple

import pytest

SRC: Final = Path(__file__).resolve().parents[2] / "src" / "gitnews"

#: Packages that must never read the clock or draw entropy. This is every package under
#: ``src/gitnews``; the equality is asserted, not assumed.
GUARDED_PACKAGES: Final = (
    "cli",
    "connectors",
    "core",
    "dedup",
    "ledger",
    "policy",
    "publisher",
    "ranking",
    "schemas",
    "store",
)

#: Attribute calls that read the wall clock or draw entropy, as ``<object>.<attr>``. Matched
#: on the trailing attribute path *after alias resolution*, so ``datetime.datetime.now()``,
#: ``dt.datetime.now()``, ``from datetime import datetime as _DT; _DT.now()`` and a bare
#: imported ``datetime.now()`` are all the same match.
FORBIDDEN_ATTRS: Final = (
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("datetime", "today"),
    ("date", "today"),
    ("time", "time"),
    ("time", "time_ns"),
    ("time", "monotonic"),
    ("time", "perf_counter"),
    ("uuid", "uuid1"),
    ("uuid", "uuid4"),
    ("os", "urandom"),
    # The project's own entropy API. A regression here is far likelier than an ``import
    # random``, and before this entry it was invisible to every check in this file.
    ("core", "new_ulid"),
    ("core", "new_id"),
    ("ids", "new_ulid"),
    ("ids", "new_id"),
)

#: Modules that may not be imported at all in a guarded package. ``random`` has no
#: deterministic use here, and an import is enough to make a later call one line away.
FORBIDDEN_MODULES: Final = ("random", "secrets")

#: Bare names that are entropy or clock sources however they were imported
#: (``from random import choice``; ``from time import time``).
FORBIDDEN_NAMES: Final = (
    "urandom",
    "randint",
    "randrange",
    "choice",
    "shuffle",
    "sample",
    "uuid1",
    "uuid4",
    "time",
    "monotonic",
    "perf_counter",
    "time_ns",
    "new_ulid",
    "new_id",
)

#: The single declared home of entropy in this codebase, as ``module -> allowed tokens``.
#:
#: ``core/ids.py`` draws the 80 bits a ULID needs; ``core/__init__.py`` re-exports the two
#: functions that do it. Nothing else may, and the narrowness is the point: these are the
#: only two entries, each names only the tokens that file actually needs, and
#: :func:`test_the_entropy_allowlist_is_narrow_and_load_bearing` fails if an entry stops
#: being necessary or starts covering more than it must.
ENTROPY_ALLOWLIST: Final = {
    "core/ids.py": frozenset({"os.urandom", "new_ulid"}),
    "core/__init__.py": frozenset({"new_ulid", "new_id"}),
}


def guarded_modules() -> list[Path]:
    return sorted(
        path
        for package in GUARDED_PACKAGES
        for path in (SRC / package).rglob("*.py")
    )


def allowance(module: Path) -> frozenset[str]:
    """Tokens ``module`` is permitted to use, per :data:`ENTROPY_ALLOWLIST`."""
    return ENTROPY_ALLOWLIST.get(module.relative_to(SRC).as_posix(), frozenset())


class _Finding(NamedTuple):
    lineno: int
    token: str
    text: str


def _attr_path(node: ast.AST) -> tuple[list[str], bool]:
    """Dotted path of an attribute or name expression, outermost last.

    The flag says whether the chain bottoms out in a plain name. ``f().urandom`` does not,
    so its root cannot be looked up in the alias table -- but the *tail* is still worth
    matching, which is why this returns the parts either way rather than giving up.
    """
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return list(reversed(parts)), True
    return list(reversed(parts)), False


def _alias_table(tree: ast.AST) -> dict[str, str]:
    """Local binding name -> the dotted thing it actually refers to.

    Without this the guard matches spelling rather than meaning, and every alias is a
    bypass. Leading dots on relative imports are dropped: ``from ..core.ids import
    new_ulid`` binds ``new_ulid`` to ``core.ids.new_ulid``, which is what the trailing-path
    matcher needs to see.
    """
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    root = alias.name.split(".")[0]
                    aliases[root] = root
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or "").strip(".")
            for alias in node.names:
                bound = alias.asname or alias.name
                aliases[bound] = f"{module}.{alias.name}" if module else alias.name
    return aliases


def _resolve(path: list[str], aliases: dict[str, str]) -> list[str]:
    """``path`` with its root expanded through the alias table."""
    if not path:
        return path
    target = aliases.get(path[0])
    if target is None:
        return path
    return [part for part in target.split(".") if part] + path[1:]


def _match_attr(path: list[str]) -> str | None:
    """The ``obj.attr`` token ``path`` violates, if any."""
    if len(path) < 2:
        return None
    tail = path[-2:]
    for obj, attr in FORBIDDEN_ATTRS:
        if tail == [obj, attr]:
            return f"{obj}.{attr}"
    return None


#: Names that are a clock or entropy source whatever they are hung off, so they can be
#: matched on the *tail* of an attribute chain whose root we cannot resolve
#: (``self._rng.uuid4()``, ``f().urandom()``). ``time``, ``choice`` and ``sample`` are
#: excluded deliberately: they are ordinary field names, and ``record.time`` must stay
#: legal -- see :data:`MUST_NOT_CATCH`.
AMBIGUOUS_AS_ATTR: Final = frozenset({"time", "choice", "sample"})
UNAMBIGUOUS_NAMES: Final = frozenset(FORBIDDEN_NAMES) - AMBIGUOUS_AS_ATTR


def violations(
    source: str, where: str, *, allow: Iterable[str] = ()
) -> list[str]:
    """Every wall-clock or entropy access in ``source``.

    ``allow`` is the set of tokens this particular module is permitted to use -- see
    :data:`ENTROPY_ALLOWLIST`. It is deliberately a parameter rather than a lookup inside
    this function so that the guard's *detection* can be tested independently of who is
    forgiven, and so a caller cannot silently widen the allowlist by editing one dict.
    """
    tree = ast.parse(source, filename=where)
    aliases = _alias_table(tree)
    permitted = frozenset(allow)
    found: list[_Finding] = []

    def record(lineno: int, token: str, text: str) -> None:
        found.append(_Finding(lineno, token, f"{where}:{lineno}: {text}"))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_MODULES:
                    record(node.lineno, f"import {root}", f"import {alias.name}")

        elif isinstance(node, ast.ImportFrom):
            # No ``node.level == 0`` filter: a relative import is an import. ``from
            # ..core.ids import new_ulid`` was invisible while that filter stood.
            module = (node.module or "").strip(".")
            root = module.split(".")[0]
            if root in FORBIDDEN_MODULES:
                record(node.lineno, f"import {root}", f"from {'.' * node.level}{module} import ...")
            for alias in node.names:
                if alias.name in FORBIDDEN_NAMES:
                    record(
                        node.lineno,
                        alias.name,
                        f"from {'.' * node.level}{module} import {alias.name}",
                    )

        elif isinstance(node, ast.Attribute):
            # Reads, not just calls. ``_f = _t.time`` hands the clock to a later ``_f()``
            # that no call-site check can see.
            parts, rooted = _attr_path(node)
            path = _resolve(parts, aliases) if rooted else parts
            token = _match_attr(path)
            if token is not None:
                record(node.lineno, token, f"{'.'.join(path)}")
            elif path and path[-1] in UNAMBIGUOUS_NAMES:
                # Root we cannot resolve, tail we can: ``f().urandom``, ``self._rng.uuid4``.
                record(node.lineno, path[-1], f"{'.'.join(path)}")

        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            path = _resolve([node.id], aliases)
            token = _match_attr(path)
            if token is not None:
                record(node.lineno, token, f"{node.id} -> {'.'.join(path)}")
            elif node.id in FORBIDDEN_NAMES:
                record(node.lineno, node.id, f"{node.id}")

        elif isinstance(node, ast.Call):
            # ``getattr(_d.datetime, "now")`` -- the attribute never appears as an
            # attribute, so the two branches above cannot see it.
            if (
                isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                attr = node.args[1].value
                parts, rooted = _attr_path(node.args[0])
                path = (_resolve(parts, aliases) if rooted else parts) + [attr]
                token = _match_attr(path)
                if token is not None:
                    record(node.lineno, token, f"getattr(..., {attr!r})")
                elif attr in FORBIDDEN_NAMES:
                    record(node.lineno, attr, f"getattr(..., {attr!r})")

    seen: set[tuple[int, str]] = set()
    out: list[str] = []
    for finding in found:
        if finding.token in permitted:
            continue
        key = (finding.lineno, finding.token)
        if key in seen:
            continue
        seen.add(key)
        out.append(finding.text)
    return out


# --------------------------------------------------------------------------------------
# What the guard must catch. This table *is* the specification of coverage: every entry is
# fed to :func:`violations` standalone and re-injected into real module text below, so a
# matcher that stops seeing one of these fails two tests rather than reporting zero.
# --------------------------------------------------------------------------------------

#: ``label -> source``. Each must produce at least one violation.
MUST_CATCH: Final = {
    # Plain spellings.
    "attr call": "import datetime\nx = datetime.datetime.now()\n",
    "from-import call": "from datetime import datetime\nx = datetime.utcnow()\n",
    "module alias": "import datetime as dt\nx = dt.date.today()\n",
    "time.time": "import time\nx = time.time()\n",
    "uuid4": "import uuid\nx = uuid.uuid4()\n",
    "import random": "import random\n",
    "from random import choice": "from random import choice\n",
    "from time import perf_counter": "from time import perf_counter\n",
    "os.urandom": "import os\nx = os.urandom(8)\n",
    # D1 finding 1 -- four idiomatic spellings that reported CLEAN against every guarded
    # module before the alias table existed.
    "bare from time import time": "from time import time\nx = time()\n",
    "datetime aliased at import": "from datetime import datetime as _DT\nx = _DT.now()\n",
    "attribute read, not a call": "import time as _t\n_f = _t.time\nx = _f()\n",
    "getattr indirection": "import datetime as _d\nx = getattr(_d.datetime, 'now')()\n",
    # D1 finding 1 -- the project's own entropy API, which passed both the call guard and
    # the package import ban.
    "project entropy api": "from gitnews.core import new_id\nx = new_id('upd', 0)\n",
    "project ulid api": "from gitnews.core.ids import new_ulid\nx = new_ulid(0)\n",
    "project entropy dotted": "import gitnews.core as c\nx = c.new_ulid(0)\n",
    # D1 finding 5 -- relative imports were skipped outright.
    "relative entropy import": "from ..core.ids import new_ulid\nx = new_ulid(0)\n",
    "relative clock import": "from .. import time\nx = time.time()\n",
    # Chains whose root is not a plain name, so the alias table cannot help and only the
    # tail is matchable.
    "unrooted entropy call": "x = _loader().urandom(8)\n",
    "attribute entropy on an object": "x = self._rng.uuid4()\n",
}

#: Shapes the guarded packages legitimately use. A guard that fires on these is unusable,
#: and the near-misses matter as much as the obvious cases.
MUST_NOT_CATCH: Final = {
    "core helper": "from gitnews.core import parse_ts\nx = parse_ts(build_time)\n",
    "subprocess": "import subprocess\nsubprocess.run(['git', 'status'])\n",
    "docstring mention": "'''A docstring that mentions datetime.now() and random.choice().'''\n",
    "tempfile": "import tempfile\nwith tempfile.TemporaryDirectory() as d:\n    pass\n",
    "dict key": "x = {'time': 1}\n",
    # Near-misses: same words, different meaning.
    "deterministic datetime": (
        "from datetime import datetime, timezone\n"
        "x = datetime.strptime(v, '%Y-%m-%dT%H:%M:%SZ')\n"
    ),
    "attribute named time on a record": "x = record.time\n",
    "os.environ is not os.urandom": "import os\nx = os.environ.get('PATH')\n",
    "make_id is not new_id": "from gitnews.core import make_id\nx = make_id('evt', u)\n",
    "getattr with a harmless name": "import os\nx = getattr(os, 'sep')\n",
    "string constants naming the api": "__all__ = ['new_ulid', 'new_id']\n",
    # The ambiguous tails, which must stay legal as ordinary field names.
    "record field named time": "x = event.first_seen.time\n",
    "field named choice": "x = ballot.choice\n",
    "field named sample": "x = corpus.sample\n",
}

#: Real modules that bypass payloads are injected into, as the audit did. A snippet in
#: isolation is a weaker test than a snippet buried in 600 lines of legitimate code.
BYPASS_HOST_MODULES: Final = (
    "publisher/render.py",
    "publisher/build.py",
    "ranking/score.py",
    "store/fixture_store.py",
)

#: The bypass payloads specifically -- the subset of :data:`MUST_CATCH` that was undetected.
BYPASS_PAYLOADS: Final = (
    "bare from time import time",
    "datetime aliased at import",
    "attribute read, not a call",
    "getattr indirection",
    "project entropy api",
    "project ulid api",
    "relative entropy import",
)


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "module", guarded_modules(), ids=lambda p: str(p.relative_to(SRC))
)
def test_module_never_reads_the_clock_or_draws_entropy(module: Path) -> None:
    found = violations(
        module.read_text(encoding="utf-8"),
        str(module.relative_to(SRC)),
        allow=allowance(module),
    )
    assert not found, (
        "wall-clock or entropy access in a deterministic package; time and entropy are "
        "inputs (BUILD_PLAN 2.3):\n" + "\n".join(found)
    )


@pytest.mark.adversarial
@pytest.mark.parametrize("label", sorted(MUST_CATCH))
def test_the_guard_catches_every_spelling_it_claims_to(label: str) -> None:
    """A detector nobody tested is a detector that reports zero for the wrong reason.

    Table-driven over :data:`MUST_CATCH` so that this test is a *specification of
    coverage* rather than a change-detector for the implementation: adding a spelling to
    the table without teaching :func:`violations` about it is a failing test.
    """
    source = MUST_CATCH[label]
    assert violations(source, "<sample>"), f"the guard missed {label!r} in:\n{source}"


@pytest.mark.adversarial
@pytest.mark.parametrize("label", sorted(MUST_NOT_CATCH))
def test_the_guard_does_not_fire_on_legitimate_code(label: str) -> None:
    source = MUST_NOT_CATCH[label]
    found = violations(source, "<sample>")
    assert not found, f"false positive on {label!r}:\n{source}\n{found}"


@pytest.mark.adversarial
@pytest.mark.parametrize("payload", BYPASS_PAYLOADS)
@pytest.mark.parametrize("host", BYPASS_HOST_MODULES)
def test_the_guard_catches_every_bypass_in_real_module_text(
    host: str, payload: str
) -> None:
    """Each known bypass, injected into a real guarded module, as the audit ran it.

    Every one of these combinations reported CLEAN before the alias table, the attribute
    read check and the entropy-API entries existed.
    """
    module = SRC / host
    source = module.read_text(encoding="utf-8") + "\n" + MUST_CATCH[payload]
    found = violations(source, host, allow=allowance(module))
    assert found, f"bypass {payload!r} undetected when injected into {host}"


@pytest.mark.adversarial
def test_the_guard_is_pointed_at_real_files() -> None:
    """A path typo would make every parametrized case vanish and the suite go green."""
    modules = guarded_modules()
    assert len(modules) >= 15, f"only {len(modules)} guarded modules found under {SRC}"
    covered = {path.relative_to(SRC).parts[0] for path in modules}
    assert covered == set(GUARDED_PACKAGES)

    # And the declared list is every package that exists, so a new one cannot arrive
    # unguarded and undiscussed.
    on_disk = {
        child.name
        for child in SRC.iterdir()
        if child.is_dir() and (child / "__init__.py").exists()
    }
    assert on_disk == set(GUARDED_PACKAGES), (
        "packages under src/gitnews are not all guarded; add them to GUARDED_PACKAGES "
        f"or justify the exclusion here. missing={sorted(on_disk - set(GUARDED_PACKAGES))} "
        f"stale={sorted(set(GUARDED_PACKAGES) - on_disk)}"
    )


@pytest.mark.adversarial
def test_entropy_has_exactly_one_declared_site() -> None:
    """Entropy exists in exactly one module, and the allowlist names it.

    This is the half of the promise the docstring makes that nothing used to check: not
    that entropy is absent, but that it has a single, declared, reviewable home.
    """
    drawing: set[str] = set()
    for module in guarded_modules():
        rel = module.relative_to(SRC).as_posix()
        # Ask without the allowlist: who *would* fire?
        raw = violations(module.read_text(encoding="utf-8"), rel)
        if any("urandom" in line for line in raw):
            drawing.add(rel)
    assert drawing == {"core/ids.py"}, (
        "entropy must have exactly one declared site (core/ids.py); found "
        f"{sorted(drawing)}"
    )


@pytest.mark.adversarial
def test_the_publication_path_never_reaches_the_entropy_api() -> None:
    """*"Entropy may never be reached from the publication path."*

    The docstring has always said this; nothing asserted it. ``new_ulid``/``new_id`` are
    the only way to draw entropy in this codebase, so the statement reduces to: no module
    outside ``core`` names them at all. The allowlist is deliberately *not* applied here --
    ``core/ids.py`` defines them and ``core/__init__.py`` re-exports them, and those two
    files are the entire permitted blast radius.
    """
    entropy_api = {"new_ulid", "new_id"}
    callers: dict[str, list[int]] = {}
    for module in guarded_modules():
        rel = module.relative_to(SRC).as_posix()
        tree = ast.parse(module.read_text(encoding="utf-8"), filename=rel)
        aliases = _alias_table(tree)
        hits: list[int] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                names = {node.id, _resolve([node.id], aliases)[-1]}
            elif isinstance(node, ast.Attribute):
                parts, rooted = _attr_path(node)
                path = _resolve(parts, aliases) if rooted else parts
                names = {path[-1]} if path else set()
            elif isinstance(node, ast.ImportFrom):
                names = {alias.name for alias in node.names}
            else:
                continue
            if names & entropy_api:
                hits.append(node.lineno)
        if hits:
            callers[rel] = sorted(hits)

    reached = {k: v for k, v in callers.items() if k not in ENTROPY_ALLOWLIST}
    assert not reached, (
        "the entropy API is reachable from the publication path; time and entropy are "
        f"inputs (BUILD_PLAN 2.3): {reached}"
    )


@pytest.mark.adversarial
def test_the_entropy_allowlist_is_narrow_and_load_bearing() -> None:
    """Every allowlist entry must be necessary, and no entry may forgive more than it needs.

    An allowlist that outlives its reason is how a guard quietly stops guarding. If a file
    is removed from the allowlist and the guard stays silent, the entry was dead; if a
    token is removed and the guard stays silent, the token was over-broad.
    """
    for rel, tokens in ENTROPY_ALLOWLIST.items():
        module = SRC / rel
        assert module.exists(), f"allowlist names a file that does not exist: {rel}"
        source = module.read_text(encoding="utf-8")

        # Necessary: without the allowlist the module is a violation.
        assert violations(source, rel), (
            f"{rel} is allowlisted but draws no entropy; delete the entry"
        )
        # Sufficient: with it, clean.
        assert not violations(source, rel, allow=tokens), (
            f"{rel} is allowlisted but still violates: "
            f"{violations(source, rel, allow=tokens)}"
        )
        # Minimal: every token is doing work.
        for token in tokens:
            narrowed = tokens - {token}
            assert violations(source, rel, allow=narrowed), (
                f"allowlist token {token!r} for {rel} forgives nothing; delete it"
            )


@pytest.mark.adversarial
def test_the_publisher_never_imports_an_entropy_or_clock_module() -> None:
    """The stronger statement, at package level.

    ``BuildContext``'s own docstring makes this promise: *"``gitnews.publisher`` imports
    neither ``datetime.now`` nor ``time`` nor ``random`` nor ``uuid``."* An import is not
    itself a violation, but in this package it is a violation waiting for one line.
    """
    banned = {"random", "secrets", "uuid", "time"}
    offenders: list[str] = []
    for module in sorted((SRC / "publisher").rglob("*.py")):
        tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
        for node in ast.walk(tree):
            roots: list[str] = []
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                # Relative imports count. ``from .. import time`` binds the clock just as
                # firmly as ``import time``, and the old ``node.level == 0`` filter meant
                # neither it nor ``from ..core.ids import new_ulid`` was ever looked at.
                module_path = (node.module or "").strip(".")
                roots = [part for part in module_path.split(".") if part]
                roots += [alias.name for alias in node.names]
            for root in roots:
                if root in banned:
                    offenders.append(
                        f"{module.relative_to(SRC)}:{node.lineno}: imports {root}"
                    )
    assert not offenders, "\n".join(offenders)
