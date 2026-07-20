"""Publish the fixture corpus into a Git ledger, from a command line.

    python platform/scripts/publish_fixtures.py /tmp/ledger
    python platform/scripts/publish_fixtures.py /tmp/ledger --replay

The deterministic publication prototype, runnable by something other than pytest. Run it
twice into two directories and compare: the trees are byte-identical and the commit hashes
match, which is the Phase 1 exit criterion (BUILD_PLAN 1.3) stated as a thing you can do
rather than a thing a test asserts.

``--replay`` publishes the ten scenario states as ten successive commits instead of the
final corpus as one, so ``git log --oneline`` in the target directory shows the change
vocabulary -- including the ``-`` of a window exit and the symbol-less subject of a
``metadata_only`` batch.

**There is deliberately no ``gitnews publish`` command.** The CLI is a read-only consumer of
a published repository (guide §35.8): a consumer able to reach the store would make every
reconstruction proof circular, because the process answering "what changed" would be holding
the database that knows. Publication is a script, consumption is the CLI, and they meet only
through committed bytes. Keep it that way.

Nothing here reads a clock or draws entropy. ``--build-time`` and ``--build-id`` default to
the pinned identity of the golden build, so the default invocation reproduces
``platform/tests/golden/expected/`` exactly -- which is asserted by
``tests/golden/test_golden_artifacts.py``.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Final

PLATFORM_DIR: Final = Path(__file__).resolve().parents[1]
FIXTURE_DIR: Final = PLATFORM_DIR / "fixtures"

if __package__ is None:  # pragma: no cover -- run as a script, not imported
    sys.path.insert(0, str(PLATFORM_DIR / "src"))

from gitnews.ledger import publish_state  # noqa: E402 -- after the sys.path bootstrap
from gitnews.store import FixtureStore, ScenarioTimeline  # noqa: E402

#: The pinned identity of the golden build. Constants, never minted: a ULID from
#: ``new_ulid()`` would change on every run and no byte comparison could survive it
#: (BUILD_PLAN 2.1).
DEFAULT_BUILD_TIME: Final = "2026-07-19T19:00:00Z"
DEFAULT_BUILD_ID: Final = "bld_01K0A2Z6RMTH7N4J9W8G5A2G01"

#: Git config for the ledger repository. Identity is pinned rather than inherited so that
#: the commit hash is a function of the corpus and nothing else -- a developer's
#: ``~/.gitconfig`` must not be able to change published bytes.
_REPO_CONFIG: Final = (
    ("user.name", "GIT News Publisher"),
    ("user.email", "publisher@example.invalid"),
    ("commit.gpgsign", "false"),
)


def init_repo(path: Path) -> Path:
    """An initialised, empty ledger repository at ``path``."""
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    for key, value in _REPO_CONFIG:
        _git(path, "config", key, value)
    return path


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)


def publish_corpus(repo: Path, *, build_time: str, build_id: str) -> int:
    """The final corpus state as one commit. Returns the number of commits made."""
    store = FixtureStore.from_directory(FIXTURE_DIR)
    result = publish_state(store, repo, build_time=build_time, build_id=build_id)
    if not result.committed:
        print(f"nothing to publish: {result.reason}")
        return 0
    print(f"{result.commit[:12]}  {result.subject}")
    return 1


def publish_replay(repo: Path) -> int:
    """Every scenario state as its own commit, in order. Returns the number of commits.

    Each step carries its own ``published_at`` and ``build_id``, so the replay is a pure
    function of the corpus -- the same ten commit hashes every time, on any machine.
    """
    timeline = ScenarioTimeline.from_directory(FIXTURE_DIR)
    commits = 0
    for step, store in timeline.replay():
        result = publish_state(
            store, repo, build_time=step.published_at, build_id=step.build_id
        )
        if not result.committed:
            print(f"{step.filename:<24} no commit: {result.reason}")
            continue
        print(f"{result.commit[:12]}  {step.filename:<24} {result.subject}")
        commits += 1
    return commits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="publish_fixtures",
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("target", type=Path, help="directory to publish the ledger into")
    parser.add_argument(
        "--replay",
        action="store_true",
        help="publish the ten scenario states as ten commits instead of one",
    )
    parser.add_argument("--build-time", default=DEFAULT_BUILD_TIME, metavar="ISO8601Z")
    parser.add_argument("--build-id", default=DEFAULT_BUILD_ID, metavar="bld_ULID")
    args = parser.parse_args(argv)

    target = args.target.resolve()
    if (target / ".git").exists():
        # Refused rather than appended to: publishing a second corpus on top of an existing
        # history would produce a diff against whatever happened to be there, and the point
        # of the script is that its output depends on the corpus alone.
        print(f"{target} already holds a git repository; publish into a fresh path")
        return 2

    init_repo(target)
    commits = (
        publish_replay(target)
        if args.replay
        else publish_corpus(target, build_time=args.build_time, build_id=args.build_id)
    )
    print(f"published {commits} commit(s) into {target}")
    return 0 if commits else 1


if __name__ == "__main__":
    sys.exit(main())
