"""One shared gate for memory-heavy work on the single small web instance.

PDF rendering, video encoding, OCR and document generation each peak at a
large share of the instance memory, so two of them at once can push the
process over its limit even when each is fine alone. ``heavy_task()``
serialises them process-wide (default: one at a time, override with
``HEAVY_TASK_CONCURRENCY``, clamped to 1..4) and returns freed pages to the
OS afterwards via :func:`release_memory`, on success and on failure alike.

``read_upload_limited`` is the matching upload guard: the declared size is
checked before any bytes are read when the framework provides it, and the
body is then read in chunks with a hard cap, so an oversized upload is
refused without ever being held whole in memory.
"""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from src.services.memory_release import release_memory

_CHUNK_BYTES = 1024 * 1024


def _concurrency() -> int:
    try:
        value = int(os.getenv("HEAVY_TASK_CONCURRENCY", "1"))
    except ValueError:
        value = 1
    return max(1, min(value, 4))


HEAVY_TASK_SEMAPHORE = asyncio.Semaphore(_concurrency())


@asynccontextmanager
async def heavy_task():
    """Run one memory-heavy job at a time; release memory when it ends."""
    async with HEAVY_TASK_SEMAPHORE:
        try:
            yield
        finally:
            release_memory()


class UploadTooLarge(ValueError):
    """The upload exceeds the caller's byte limit."""


async def read_upload_limited(upload, limit: int) -> bytes:
    """Read an UploadFile with a hard cap, refusing oversized files early.

    The declared ``upload.size`` (when present) is checked before reading a
    single byte; the body is then streamed in 1 MiB chunks and aborted as
    soon as the running total passes ``limit``.
    """
    declared = getattr(upload, "size", None)
    if isinstance(declared, int) and declared > limit:
        raise UploadTooLarge(f"upload exceeds {limit} bytes")
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise UploadTooLarge(f"upload exceeds {limit} bytes")
        chunks.append(chunk)
    return b"".join(chunks)
