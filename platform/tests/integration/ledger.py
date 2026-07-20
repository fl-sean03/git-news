"""Test-side access to the shipped ledger wiring. Contains no tests, and no product logic.

The store -> ranking -> publisher join used to be defined here. It is shipped code now
(:mod:`gitnews.ledger`), because profile membership and per-profile importance re-derivation
are product decisions: while they lived in this file the golden bytes partly asserted the
behaviour of the test harness, and the publication prototype could not be run by anything
but pytest. ``StoreSource``, ``ranking_plans`` and ``publish_state`` are re-exported below so
every suite keeps one import site, but the definitions are in ``src/``.

What remains here is genuinely test-scoped: the pinned identity of the golden build, corpus
loaders, and the git helpers a test needs to inspect a repository it just published into.

Everything is a pure function of ``(store, build_time, build_id)``. No wall clock, no
entropy, no network (BUILD_PLAN 2.3).
"""

from __future__ import annotations

import functools
import os
import subprocess
from pathlib import Path
from typing import Any, Final

from gitnews.ledger import StoreSource, publish_state, ranking_plans
from gitnews.publisher import BuildContext
from gitnews.store import FixtureStore, ScenarioTimeline

__all__ = [
    "GOLDEN_BUILD_ID",
    "GOLDEN_BUILD_TIME",
    "StoreSource",
    "build_context",
    "corpus_store",
    "generated_paths",
    "git",
    "init_repo",
    "load_corpus",
    "load_timeline",
    "publish_state",
    "ranking_plans",
    "scenario_timeline",
    "tracked_files",
    "tree_bytes",
]

PLATFORM_DIR: Final = Path(__file__).resolve().parents[2]
FIXTURE_DIR: Final = PLATFORM_DIR / "fixtures"

#: The pinned identity of the golden build. Constants, never minted: a ULID from
#: ``new_ulid()`` would change on every run and no golden byte comparison could survive it
#: (BUILD_PLAN 2.1). The stem is the corpus stem so a reader can see the two came from one
#: system.
GOLDEN_BUILD_TIME: Final = "2026-07-19T19:00:00Z"
GOLDEN_BUILD_ID: Final = "bld_01K0A2Z6RMTH7N4J9W8G5A2G01"


def build_context(build_time: str, build_id: str, **overrides: Any) -> BuildContext:
    """A :class:`BuildContext` from a *full* ``bld_`` identifier.

    Distinct from :func:`gitnews.publisher.context.build_context`, which takes a bare ULID
    body and prefixes it. Every identifier in the fixture corpus is written out in full, so
    the harness wants the constructor that accepts one.
    """
    return BuildContext(build_time=build_time, build_id=build_id, **overrides)


def load_corpus(root: Path | None = None) -> FixtureStore:
    """Read the fixture corpus off disk. Uncached, every time.

    The byte-identical-rebuild gate is worded *"given a fixed fixture database"*, and the
    load step -- directory globbing, JSON parse, dict construction -- is part of that
    database. A determinism test that built twice from one cached object would deduplicate
    the load away and could not see a store whose row order was not stable, which is exactly
    the nondeterminism a real database would introduce. Any test comparing two builds calls
    this rather than :func:`corpus_store`.
    """
    return FixtureStore.from_directory(root or FIXTURE_DIR)


@functools.cache
def corpus_store(root: Path | None = None) -> FixtureStore:
    """The full fixture corpus: the ledger's final state after all ten scenarios.

    Cached because loading revalidates ten documents, five events and a registry against
    the public schemas, and the cross-module suites load it in almost every test. Safe to
    share: :class:`FixtureStore` is immutable and every accessor deep-copies on the way out.
    Not safe for a determinism comparison -- use :func:`load_corpus` there.
    """
    return load_corpus(root)


def load_timeline(root: Path | None = None) -> ScenarioTimeline:
    """Read the scenario timeline off disk. Uncached, every time.

    :func:`load_corpus`'s argument, applied to the replay: a test comparing two replays for
    byte-identity must parse the scenario directory twice, or the glob and the ten JSON
    loads are shared between the runs it is supposed to be comparing.
    """
    return ScenarioTimeline.from_directory(root or FIXTURE_DIR)


@functools.cache
def scenario_timeline(root: Path | None = None) -> ScenarioTimeline:
    """The ten-step replay, rooted at the fixture corpus. Cached; see :func:`corpus_store`."""
    return load_timeline(root)


# --------------------------------------------------------------------------------------
# git helpers
# --------------------------------------------------------------------------------------

#: Environment for every git call a test makes. Mirrors
#: :func:`gitnews.publisher.gitio.commit_env`: config routed to ``/dev/null`` so a
#: developer's ``~/.gitconfig`` cannot change what a test observes, and ``LC_ALL=C`` so
#: git's own output is not locale-formatted.
_GIT_ENV: Final = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "HOME": "/nonexistent",
    "TZ": "UTC",
    "LC_ALL": "C",
    "LANG": "C",
}


def _env() -> dict[str, str]:
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **_GIT_ENV}


def init_repo(path: Path) -> Path:
    """An initialised, empty ledger repository.

    Duplicated from the ``temp_git_repo`` conftest fixture rather than reused, because
    several tests need *two* repositories in one test -- which is the entire shape of the
    byte-identical-rebuild assertion -- and a function-scoped fixture yields one.
    """
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "GIT News Publisher")
    git(path, "config", "user.email", "publisher@example.invalid")
    git(path, "config", "commit.gpgsign", "false")
    return path


def git(repo: Path, *args: str) -> str:
    """Run git in ``repo`` and return stdout. Raises on a non-zero exit."""
    completed = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        env=_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({completed.returncode}) in {repo}: "
            f"{completed.stderr.strip()}"
        )
    return completed.stdout


def tracked_files(repo: Path, ref: str = "HEAD") -> list[str]:
    """Every path Git has at ``ref``, sorted."""
    listing = git(repo, "ls-tree", "-r", "--name-only", ref)
    return sorted(line for line in listing.splitlines() if line)


def tree_bytes(repo: Path) -> dict[str, bytes]:
    """Every non-``.git`` file in the working tree, by repository-relative path.

    Bytes rather than text. The determinism gate is about what lands on disk, and a text
    comparison would silently normalise a line ending -- which is one of the things the
    gate exists to catch (``gitio.GIT_CONFIG_OVERRIDES``, ``core.autocrlf``).
    """
    return {
        str(path.relative_to(repo)): path.read_bytes()
        for path in sorted(repo.rglob("*"))
        if path.is_file() and ".git" not in path.parts
    }


def generated_paths(repo: Path) -> list[str]:
    """Working-tree paths under the generated artifact families, sorted."""
    families = ("corrections/", "digests/", "events/", "rankings/", "sources/", "updates/")
    return sorted(
        path
        for path in tree_bytes(repo)
        if path.startswith(families) or path.startswith("latest.")
    )
