"""Finds what freezes the daemon's event loop: a thread watches a heartbeat the loop beats, and when the loop misses it for
half a second, logs where the loop's thread is stuck. A frozen loop delays everything: the page's status, the
phone, the next reply.
"""

import asyncio
import sys
import threading
import time
import traceback

from loguru import logger

STALL_SECS = 0.5
_beat = time.monotonic()


async def heartbeat() -> None:
    global _beat
    while True:
        _beat = time.monotonic()
        await asyncio.sleep(0.1)


class Watchdog(threading.Thread):
    """Runs until stop(): the daemon's lifespan stops it when its loop ends, which may be one of many in a process."""

    def __init__(self, loop_thread_id: int):
        super().__init__(name="loop-watchdog", daemon=True)
        self.loop_thread_id = loop_thread_id
        self._stopped = threading.Event()

    def run(self) -> None:
        reported = 0.0
        while not self._stopped.wait(0.1):  # not time.sleep: where that returns at once, this would spin on the GIL
            stalled = time.monotonic() - _beat
            if stalled > STALL_SECS and time.monotonic() - reported > 5:
                frame = sys._current_frames().get(self.loop_thread_id)
                where = "".join(traceback.format_stack(frame)[-6:]) if frame else "(no frame)"
                logger.warning(f"event loop stalled {stalled:.1f}s, in:\n{where}")
                reported = time.monotonic()

    def stop(self) -> None:
        self._stopped.set()


def start(loop_thread_id: int) -> Watchdog:
    """Call from the loop's thread, with its own threading.get_ident()."""
    watch = Watchdog(loop_thread_id)
    watch.start()
    return watch
