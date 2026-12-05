"""File hashing helpers.

Files are read in binary chunks, so large files never need to fit in memory
and file content is never interpreted or executed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

CHUNK_SIZE = 64 * 1024  # 64 KiB


def hash_file(path: Path, chunk_size: int = CHUNK_SIZE) -> tuple[str, int]:
    """Compute the SHA-256 digest of a file.

    Args:
        path: File to read (opened read-only, binary mode).
        chunk_size: Number of bytes read per iteration.

    Returns:
        A tuple ``(hex_digest, bytes_read)``. ``bytes_read`` is the exact
        number of bytes that went into the hash, so the size always matches
        the digest.

    Raises:
        OSError: If the file cannot be opened or read. The caller decides
            how to record the failure.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")

    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total
