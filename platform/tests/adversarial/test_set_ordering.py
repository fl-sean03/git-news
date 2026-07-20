"""PYTHONHASHSEED must not change a single byte (BUILD_PLAN 2.3, ADR-0005).

*"No ``set`` iteration, no ``dict`` reordering, no locale-dependent formatting, no
PYTHONHASHSEED sensitivity."*

Set iteration order in CPython is a function of the per-process string hash seed. A build
that iterated a set of event ids anywhere on the path to output would produce a different
ordering on every run -- and *not* on repeated runs inside one process, which is why an
in-process determinism test cannot see it. The bug would surface as an unexplainable diff
on a colleague's machine, months later.

So the subprocesses here are the point. Two interpreters are actually spawned with different
``PYTHONHASHSEED`` values, each builds the whole ledger, and the resulting trees are compared
byte for byte. Nothing weaker tests the property being claimed.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest

from gitnews.store.scenario import SCENARIO_NAMES

pytestmark = pytest.mark.adversarial

PLATFORM_DIR: Final = Path(__file__).resolve().parents[2]

#: Seeds chosen to be far apart and to include the two special values: ``0`` disables hash
#: randomization entirely, so a run at 0 and a run at a large seed differ maximally.
SEEDS: Final = ("0", "1", "17", "4294967295")

#: The build, as a standalone script. A file rather than ``-c`` so a traceback from the
#: child names real line numbers, which matters because debugging a failure here means
#: debugging something that only happens in another process.
BUILD_SCRIPT: Final = '''
import hashlib, json, sys
from pathlib import Path

from integration.ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    init_repo,
    publish_state,
    scenario_timeline,
    tree_bytes,
)

target = Path(sys.argv[1])

# Single-shot build of the whole corpus.
one = init_repo(target / "one")
publish_state(corpus_store(), one, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID)

# And the ten-step replay, which exercises far more of the classification paths -- the
# places a set would most plausibly be iterated.
many = init_repo(target / "many")
subjects = []
for step, store in scenario_timeline().replay():
    result = publish_state(
        store, many, build_time=step.published_at, build_id=step.build_id
    )
    subjects.append(result.subject)

digest = {}
for label, repo in (("one", one), ("many", many)):
    for path, payload in sorted(tree_bytes(repo).items()):
        digest[f"{label}/{path}"] = hashlib.sha256(payload).hexdigest()

print(json.dumps({"digest": digest, "subjects": subjects}, sort_keys=True))
'''


def run_build(script: Path, workdir: Path, seed: str) -> dict:
    """Build the ledger in a fresh interpreter at ``seed`` and return its output digest."""
    env = {
        **os.environ,
        "PYTHONHASHSEED": seed,
        "PYTHONPATH": os.pathsep.join(
            [str(PLATFORM_DIR / "src"), str(PLATFORM_DIR / "tests")]
        ),
        # Pinned for the same reason the publisher pins them: a locale or timezone
        # difference between two runs is exactly the kind of environment sensitivity this
        # test exists to rule out.
        "LC_ALL": "C",
        "LANG": "C",
        "TZ": "UTC",
    }
    completed = subprocess.run(
        [sys.executable, str(script), str(workdir)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        cwd=str(PLATFORM_DIR),
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"build at PYTHONHASHSEED={seed} failed ({completed.returncode}):\n"
            f"{completed.stderr}"
        )
    return json.loads(completed.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def script(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("hashseed") / "build_ledger.py"
    path.write_text(BUILD_SCRIPT, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def results(script: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    """One full build per seed, in its own interpreter. Module-scoped: four builds, not
    four per test."""
    root = tmp_path_factory.mktemp("seeds")
    return {seed: run_build(script, root / f"seed-{seed}", seed) for seed in SEEDS}


def test_the_subprocesses_really_ran_with_different_seeds(script: Path, tmp_path: Path) -> None:
    """A guard on the harness.

    If ``PYTHONHASHSEED`` were not reaching the child, every comparison below would pass
    for the wrong reason and the file would be decoration. Asserted by observing that the
    child's own ``hash()`` of a string actually differs between two seeds.
    """
    probe = tmp_path / "probe.py"
    probe.write_text("print(hash('gitnews'))\n", encoding="utf-8")
    hashes = {
        seed: subprocess.run(
            [sys.executable, str(probe)],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for seed in SEEDS
    }
    assert len(set(hashes.values())) > 1, (
        f"PYTHONHASHSEED is not reaching the subprocess; every seed hashed to {hashes}"
    )


def test_every_artifact_is_byte_identical_across_hash_seeds(results: dict[str, dict]) -> None:
    """The claim itself.

    Compared as a whole mapping so a failure names every file that moved, not the first.
    """
    baseline_seed = SEEDS[0]
    baseline = results[baseline_seed]["digest"]
    for seed in SEEDS[1:]:
        other = results[seed]["digest"]
        assert sorted(other) == sorted(baseline), (
            f"seed {seed} produced a different set of files than seed {baseline_seed}: "
            f"{sorted(set(other) ^ set(baseline))}"
        )
        differing = sorted(path for path in baseline if other[path] != baseline[path])
        assert not differing, (
            f"{len(differing)} artifact(s) differ between PYTHONHASHSEED="
            f"{baseline_seed} and PYTHONHASHSEED={seed}: {differing}"
        )


def test_commit_subjects_are_byte_identical_across_hash_seeds(
    results: dict[str, dict],
) -> None:
    """The commit history is output too.

    A manifest bucket populated from a set would reorder its ids without changing the
    counts, so the subject would match while the manifest did not -- and vice versa. Both
    are checked.
    """
    baseline = results[SEEDS[0]]["subjects"]
    for seed in SEEDS[1:]:
        assert results[seed]["subjects"] == baseline, f"seed {seed} wrote a different history"


def test_the_build_actually_produced_a_ledger(results: dict[str, dict]) -> None:
    """A build that silently produced nothing would be identical across every seed."""
    digest = results[SEEDS[0]]["digest"]
    assert any(path.startswith("one/events/") for path in digest)
    assert any(path.startswith("many/events/") for path in digest)
    assert "one/latest.json" in digest
    assert len(results[SEEDS[0]]["subjects"]) == len(SCENARIO_NAMES)
    assert all(subject for subject in results[SEEDS[0]]["subjects"])


def test_the_digest_would_notice_a_one_byte_change() -> None:
    """The comparison is over SHA-256 of file contents, so this is arithmetic -- but a
    digest computed over the wrong thing (a path list, a length) would compare equal for
    every change that preserved it, and the whole file would be decoration."""
    assert hashlib.sha256(b"a").hexdigest() != hashlib.sha256(b"b").hexdigest()
