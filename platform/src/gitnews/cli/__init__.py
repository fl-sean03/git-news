"""The ``gitnews`` command line: a consumer of the published ledger.

Everything here reads a repository. Nothing here writes one, and nothing here can reach the
event store or the fixture corpus -- guide §35.8 asks for proof that a client can reconstruct
what changed from the published diff alone, and a client able to consult the database would
prove nothing (see :mod:`gitnews.cli.repo`).

Split by audience rather than by command. :mod:`~gitnews.cli.repo` answers "what does the
repository say", :mod:`~gitnews.cli.validate` answers "is what it says well-formed",
:mod:`~gitnews.cli.format` decides how a person sees it, and :mod:`~gitnews.cli.main` is the
Typer app that wires the three together. The first two are importable on their own, so an
embedding caller can read a ledger without acquiring a CLI.
"""

from __future__ import annotations

from gitnews.cli.main import (
    EXIT_ERROR,
    EXIT_NOT_IMPLEMENTED,
    EXIT_OK,
    EXIT_VALIDATION,
    app,
)
from gitnews.cli.repo import (
    Change,
    HistoryEntry,
    NotFound,
    Repository,
    RepositoryError,
    Update,
)
from gitnews.cli.validate import Report, validate_repository

__all__ = [
    "EXIT_ERROR",
    "EXIT_NOT_IMPLEMENTED",
    "EXIT_OK",
    "EXIT_VALIDATION",
    "Change",
    "HistoryEntry",
    "NotFound",
    "Report",
    "Repository",
    "RepositoryError",
    "Update",
    "app",
    "validate_repository",
]
