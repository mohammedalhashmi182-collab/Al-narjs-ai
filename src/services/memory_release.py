"""Give freed memory back to the operating system after heavy background work.

Python frees objects as soon as nothing references them, but glibc often keeps the freed pages in
its arenas, so the process RSS stays high. Collecting cycles and asking glibc to trim returns those
pages. Results of the work are never touched; any failure here is ignored.
"""
from __future__ import annotations

import gc
import sys


def release_memory() -> None:
    try:
        gc.collect()
        if sys.platform.startswith("linux"):
            import ctypes

            ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:  # noqa: BLE001 - releasing memory must never break the caller
        pass
