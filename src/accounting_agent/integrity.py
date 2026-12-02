"""Verify a stored source snapshot before review or financial actions."""

import hashlib
from pathlib import Path

MAX_BYTES = 20_000_000


def checked_bytes(path, expected, limit=MAX_BYTES):
    try:
        with Path(path).open("rb") as source:
            data = source.read(limit + 1)
    except OSError as exc:
        raise ValueError("Stored source unavailable; no action allowed") from exc
    if (
        len(data) > limit
        or not expected
        or hashlib.sha256(data).hexdigest() != expected
    ):
        raise ValueError("Stored source checksum mismatch; no action allowed")
    return data


def verify_document(document):
    if document.get("source"):
        checked_bytes(document["source"], document.get("hash"))
