"""Golden artifacts: given fixed inputs, assert the exact public bytes (guide §23.3).

The full fixture corpus is published at the pinned ``build_time`` into a temporary
repository, and every generated file is compared byte for byte against a copy committed
under ``tests/golden/expected/``. Any unintended change to any published artifact fails
here, which is the only test in the suite that can catch a renderer that started emitting
correct-but-different output.

**Regeneration is deliberate, never automatic.** ``pytest --update-golden`` rewrites the
tree; nothing else does. A golden file that a test could quietly refresh is a golden file
that records whatever the code last did, which is the opposite of the point.

**Bytes, not parsed objects.** Key order, indentation, trailing newline, and line endings
are the contract (BUILD_PLAN 2.3) -- a comparison of parsed JSON would pass for a build
that emitted CRLF or dropped the sorted-key rule, and both would show up as a whole-file
diff in every consumer's next ``git pull``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from integration.ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    generated_paths,
    init_repo,
    publish_state,
    tree_bytes,
)

EXPECTED_DIR = Path(__file__).resolve().parent / "expected"
PLATFORM_DIR = Path(__file__).resolve().parents[2]
PUBLISH_SCRIPT = PLATFORM_DIR / "scripts" / "publish_fixtures.py"

pytestmark = pytest.mark.golden


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The canonical golden build. Module-scoped: one build, many assertions."""
    repo = init_repo(tmp_path_factory.mktemp("golden") / "ledger")
    result = publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    assert result.committed, "the golden build must produce a commit"
    return repo


def expected_paths() -> list[str]:
    return sorted(
        str(path.relative_to(EXPECTED_DIR))
        for path in EXPECTED_DIR.rglob("*")
        if path.is_file()
    )


def regenerate(repo: Path) -> None:
    """Replace ``expected/`` with the freshly built tree."""
    if EXPECTED_DIR.exists():
        shutil.rmtree(EXPECTED_DIR)
    for path, payload in tree_bytes(repo).items():
        target = EXPECTED_DIR / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)


def test_golden_tree_matches(built: Path, update_golden: bool) -> None:
    """Every generated artifact, byte for byte.

    The whole tree is compared in one test rather than parametrized per file. A
    parametrized version reads better in the output and hides the thing worth seeing: when
    a renderer changes, the failure is the *set* of files that moved, and thirty separate
    red lines make that set harder to read than one.
    """
    if update_golden:
        regenerate(built)
        pytest.skip(f"--update-golden: rewrote {EXPECTED_DIR}")

    assert EXPECTED_DIR.is_dir(), (
        f"no golden tree at {EXPECTED_DIR}; generate it with "
        f"`pytest tests/golden --update-golden` and read every file before committing it"
    )

    actual = tree_bytes(built)
    expected = {
        path: (EXPECTED_DIR / path).read_bytes() for path in expected_paths()
    }

    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    assert not missing, f"golden files the build no longer produces: {missing}"
    assert not unexpected, f"the build produced artifacts with no golden file: {unexpected}"

    differing = sorted(path for path in expected if actual[path] != expected[path])
    if differing:
        first = differing[0]
        pytest.fail(
            f"{len(differing)} artifact(s) differ from golden: {differing}\n\n"
            f"--- first difference: {first} ---\n"
            f"expected ({len(expected[first])} bytes):\n"
            f"{expected[first].decode('utf-8', 'replace')[:2000]}\n"
            f"--- actual ({len(actual[first])} bytes) ---\n"
            f"{actual[first].decode('utf-8', 'replace')[:2000]}"
        )


def test_the_shipped_publish_script_reproduces_the_golden_tree(tmp_path: Path) -> None:
    """A shipped code path, run from a command line, produces this exact ledger.

    Until ``gitnews.ledger`` existed, the store -> ranking -> publisher join lived in
    ``tests/integration/ledger.py``: the golden bytes below partly asserted the behaviour of
    test glue, and the publication prototype could not be run by anything but pytest. This
    test is the statement that neither is true any more -- ``scripts/publish_fixtures.py``,
    spawned as a subprocess with no pytest in the picture, writes the same bytes.

    It also pins the script's default ``--build-time``/``--build-id`` to the golden identity
    without a second copy of the constants: if the defaults drift, the trees stop matching
    and this fails. A constant asserted equal somewhere is a constant; a constant written
    down twice is a future disagreement.
    """
    target = tmp_path / "ledger"
    completed = subprocess.run(
        [sys.executable, str(PUBLISH_SCRIPT), str(target)],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "HOME": "/nonexistent",
            "LC_ALL": "C",
            "LANG": "C",
            "TZ": "UTC",
        },
    )
    assert completed.returncode == 0, f"{completed.stdout}\n{completed.stderr}"

    actual = tree_bytes(target)
    expected = {path: (EXPECTED_DIR / path).read_bytes() for path in expected_paths()}
    assert sorted(actual) == sorted(expected), (
        f"the script's tree differs from golden: {sorted(set(actual) ^ set(expected))}"
    )
    differing = sorted(path for path in expected if actual[path] != expected[path])
    assert not differing, f"the script produced different bytes at: {differing}"


def test_the_golden_tree_covers_every_artifact_family(built: Path) -> None:
    """A golden set that lost a family would go on passing while it published nothing.

    The families are named explicitly rather than derived from the build, which is the
    point: this test knows what the ledger is supposed to contain and would notice a
    renderer that stopped running.
    """
    paths = set(generated_paths(built))
    families = {
        "latest.json",
        "latest.jsonl",
        "latest.md",
        "sources/registry.json",
        "corrections/2026-07.jsonl",
        "digests/daily/2026-07-19.md",
        "updates/2026/07/19/1900.jsonl",
    }
    assert families <= paths, f"missing: {sorted(families - paths)}"
    assert len([p for p in paths if p.startswith("events/")]) == 5
    assert len([p for p in paths if p.startswith("rankings/")]) == 9


def test_every_golden_file_is_utf8_with_lf_endings_and_one_trailing_newline() -> None:
    """The three byte-level rules, asserted on the committed golden tree itself.

    On the golden files rather than on the build, so a regeneration performed on a
    Windows checkout -- or through an editor that "helpfully" normalized something --
    cannot enter the repository unnoticed.
    """
    for path in expected_paths():
        payload = (EXPECTED_DIR / path).read_bytes()
        text = payload.decode("utf-8")  # raises on any non-UTF-8 byte
        assert b"\r" not in payload, f"{path} contains a CR byte"
        assert text.endswith("\n"), f"{path} does not end with a newline"
        assert not text.endswith("\n\n"), f"{path} ends with a blank line"


def test_every_golden_markdown_file_carries_the_synthetic_banner() -> None:
    """BUILD_PLAN 2.10, checked where it matters most.

    These files are committed into a public repository. A synthetic news digest sitting in
    ``tests/golden/expected`` with no label is exactly the misinformation hazard the
    fixture rules exist to prevent, and unlike the generated tree it is not temporary.
    """
    markdown = [path for path in expected_paths() if path.endswith(".md")]
    assert markdown, "the golden tree should contain the human-readable artifacts"
    for path in markdown:
        text = (EXPECTED_DIR / path).read_text(encoding="utf-8")
        assert "SYNTHETIC DATA" in text, path
        assert "data_status: fixture" in text, path


def test_no_golden_artifact_names_a_real_world_entity() -> None:
    """A tripwire, not a proof.

    Full entity checking is not something a test can do. What it can do is fail loudly if
    a real country code, a real TLD, or a live-data label appears -- the three ways a
    fixture stops being obviously fictional (BUILD_PLAN 2.10).
    """
    banned = (
        '"data_status": "live"',
        '"data_status":"live"',
        "://www.",
        ".com/",
        ".gov/",
        ".org/",
    )
    for path in expected_paths():
        text = (EXPECTED_DIR / path).read_text(encoding="utf-8")
        for needle in banned:
            assert needle not in text, f"{path} contains {needle!r}"
        for code in ('"US"', '"GB"', '"CN"', '"RU"', '"FR"', '"DE"', '"JP"'):
            assert code not in text, f"{path} contains real country code {code}"
