"""Shared pytest fixtures.

Every fixture here is deterministic. Nothing in the test suite may read the wall clock,
touch the network, or depend on filesystem ordering -- those are the three things that
silently break the byte-identical-rebuild guarantee (dev guide §16.2).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

PLATFORM_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PLATFORM_DIR.parent
SCHEMA_DIR = REPO_ROOT / "schema"
FIXTURE_DIR = PLATFORM_DIR / "fixtures"
GOLDEN_DIR = PLATFORM_DIR / "tests" / "golden"

#: Pinned build time for every deterministic test. Chosen to sit just after the last
#: fixture scenario so the full corpus is inside the active window.
FIXED_BUILD_TIME = "2026-07-19T19:00:00Z"


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def schema_dir_path() -> Path:
    return SCHEMA_DIR


@pytest.fixture(scope="session")
def fixture_dir() -> Path:
    return FIXTURE_DIR


@pytest.fixture(scope="session")
def golden_dir() -> Path:
    return GOLDEN_DIR


@pytest.fixture
def build_time() -> str:
    """The pinned publication timestamp. Never ``now()``."""
    return FIXED_BUILD_TIME


@pytest.fixture
def temp_git_repo(tmp_path: Path) -> Path:
    """An initialised, isolated git repository for publication tests.

    Identity and config are set explicitly so commit generation cannot pick up the
    developer's global git config and produce machine-dependent output.
    """
    repo = tmp_path / "ledger"
    repo.mkdir()
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
        "GIT_CONFIG_SYSTEM": "/dev/null",
    }
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "config", "user.name", "GIT News Publisher"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "config", "user.email", "publisher@example.invalid"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=repo, check=True, env=env)
    return repo


@pytest.fixture
def update_golden(request: pytest.FixtureRequest) -> bool:
    """True when the suite was invoked with ``--update-golden``.

    Golden files encode the exact public bytes. Regenerating them must always be a
    deliberate act, never a side effect of a test run.
    """
    return bool(request.config.getoption("--update-golden"))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-golden",
        action="store_true",
        default=False,
        help="Rewrite golden artifacts instead of asserting against them.",
    )
