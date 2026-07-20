"""The CLI must not be able to see the database. Enforced, not trusted.

Guide §35.8 asks for a proof that a consumer inspecting only the published diff can
reconstruct what changed. The CLI is what does the inspecting, so its isolation from the
producing side *is* the proof. A single ``from gitnews.store import ...`` added later --
plausibly, to "resolve an event more efficiently" -- would leave every command still passing
its own tests while quietly making the §35.8 claim vacuous.

Import statements are read out of the AST rather than by grepping text, so a name inside a
docstring or a comment cannot fail the build and a lazily-imported one inside a function
cannot escape it.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import gitnews.cli

CLI_DIR = Path(gitnews.cli.__file__).resolve().parent

#: Modules the consumer side may never reach. ``store`` is the database and ``fixtures`` is
#: the corpus the ledger was generated from; either one would let a command answer from
#: something other than the published bytes.
FORBIDDEN = ("gitnews.store", "gitnews.fixtures")

#: The producer. Not forbidden outright -- ``gitnews.core`` and ``gitnews.schemas`` are shared
#: contract, and ``gitnews.ranking`` is a pure function library the README requires
#: ``explain-rank`` to use -- but the publisher itself is the other half of the system, and
#: importing it would let a rendering decision leak into the published format or the reverse.
DISCOURAGED = ("gitnews.publisher",)


def cli_modules() -> list[Path]:
    return sorted(CLI_DIR.glob("*.py"))


def imported_names(path: Path) -> set[str]:
    """Every module named by an import anywhere in the file, including inside functions."""
    found: set[str] = set()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def test_there_are_cli_modules_to_check() -> None:
    """Guards the guard: a glob that matched nothing would make every test below vacuous."""
    assert len(cli_modules()) >= 4


@pytest.mark.parametrize("path", cli_modules(), ids=lambda p: p.name)
def test_no_cli_module_imports_the_store_or_the_fixtures(path: Path) -> None:
    for name in imported_names(path):
        for forbidden in FORBIDDEN:
            assert not (name == forbidden or name.startswith(forbidden + ".")), (
                f"{path.name} imports {name}. The CLI is the consumer half of the guide §35.8 "
                f"proof and must read published artifacts only; a reader able to consult the "
                f"store proves nothing."
            )


@pytest.mark.parametrize("path", cli_modules(), ids=lambda p: p.name)
def test_no_cli_module_imports_the_publisher(path: Path) -> None:
    for name in imported_names(path):
        for discouraged in DISCOURAGED:
            assert not (name == discouraged or name.startswith(discouraged + ".")), (
                f"{path.name} imports {name}. Producer and consumer are deliberately separate: "
                f"anything the CLI needs from the publisher is something the published contract "
                f"should carry instead."
            )


def test_importing_the_cli_does_not_pull_in_the_store() -> None:
    """The static check above covers source; this covers what actually loads.

    A transitive import through some future shared module would satisfy the AST scan and still
    put the database in the process.
    """
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import gitnews.cli, sys; "
            "print(','.join(sorted(m for m in sys.modules if m.startswith('gitnews.'))))",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = set(result.stdout.strip().split(","))
    assert not {m for m in loaded if m.startswith("gitnews.store")}
    assert not {m for m in loaded if m.startswith("gitnews.publisher")}


#: Modules that provide a clock or entropy. The CLI imports none of them, which is a stronger
#: and far more legible statement than trying to recognise every spelling of ``now()``.
NON_DETERMINISTIC = ("datetime", "time", "random", "uuid", "secrets")


@pytest.mark.parametrize("path", cli_modules(), ids=lambda p: p.name)
def test_the_cli_holds_no_clock_and_no_entropy(path: Path) -> None:
    """``--since`` resolves against the ledger's own last publication, never the wall clock.

    Same rule the publisher lives under (BUILD_PLAN 2.3), for a different reason. Here it is
    what makes two runs of one command against one clone agree, and therefore what makes the
    CLI usable as the oracle in an end-to-end test: an assertion about ``gitnews diff`` output
    would otherwise depend on the hour the suite ran.
    """
    for name in imported_names(path):
        root = name.split(".")[0]
        assert root not in NON_DETERMINISTIC, (
            f"{path.name} imports {name}. Time and entropy are inputs to this CLI -- the "
            f"time anchor comes from latest.json's generated_at, or from --now."
        )


def test_the_no_clock_check_would_notice_a_violation(tmp_path: Path) -> None:
    """Guards the guard. A scan that silently matched nothing would pass forever."""
    offender = tmp_path / "offender.py"
    offender.write_text("from datetime import datetime\nx = datetime.now()\n")
    assert "datetime" in {n.split(".")[0] for n in imported_names(offender)}
