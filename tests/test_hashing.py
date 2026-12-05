"""Tests for the SHA-256 hashing helper."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.observer.hashing import hash_file

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
ABC_SHA256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_empty_file_has_known_digest(empty_workspace: Path) -> None:
    target = empty_workspace / "empty.bin"
    target.write_bytes(b"")
    assert hash_file(target) == (EMPTY_SHA256, 0)


def test_known_content_digest(empty_workspace: Path) -> None:
    target = empty_workspace / "abc.txt"
    target.write_bytes(b"abc")
    assert hash_file(target) == (ABC_SHA256, 3)


def test_multi_chunk_read_matches_single_read(empty_workspace: Path) -> None:
    data = bytes(range(256)) * 1000  # 256,000 bytes
    target = empty_workspace / "large.bin"
    target.write_bytes(data)

    digest, size = hash_file(target, chunk_size=7)  # forces many small reads

    assert digest == hashlib.sha256(data).hexdigest()
    assert size == len(data)


def test_invalid_chunk_size_rejected(empty_workspace: Path) -> None:
    target = empty_workspace / "a.txt"
    target.write_bytes(b"a")
    with pytest.raises(ValueError):
        hash_file(target, chunk_size=0)


def test_missing_file_raises(empty_workspace: Path) -> None:
    with pytest.raises(FileNotFoundError):
        hash_file(empty_workspace / "does-not-exist.txt")
