"""Shared pytest fixtures.

Every workspace used by the tests is created by the application inside the
system temporary directory and removed afterwards. No personal folders are
ever touched.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.observer.workspace import create_workspace, remove_workspace


@pytest.fixture
def empty_workspace() -> Iterator[Path]:
    """An application-created workspace with no content files."""
    path = create_workspace(seed=False)
    yield path
    if path.exists():
        remove_workspace(path)


@pytest.fixture
def seeded_workspace() -> Iterator[Path]:
    """An application-created workspace filled with synthetic sample files."""
    path = create_workspace(seed=True)
    yield path
    if path.exists():
        remove_workspace(path)
