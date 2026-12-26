"""Persist streamed public answer text without blocking provider token reads."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextvars import copy_context


class AgentDeltaBuffer:
    """One ordered writer per active stream; semantic events drain before publishing.

    The first delta is eligible immediately. Subsequent deltas are coalesced for
    at most interval seconds, even if no further provider chunk arrives. Pending
    text is bounded for backpressure, not truncated. Writes remain durable before
    event delivery, preserving replay and reset semantics.
    """

    def __init__(
        self,
        write: Callable[[str], None],
        *,
        interval: float = 0.08,
        batch_chars: int = 128,
        max_pending_chars: int = 65536,
    ) -> None:
        self._write = write
        self._interval = interval
        self._batch_chars = batch_chars
        self._max_pending = max_pending_chars
        self._cv = threading.Condition()
        self._parts: list[str] = []
        self._chars = 0
        self._last_started = float("-inf")
        self._writing = False
        self._force = False
        self._closed = False
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None

    def append(self, text: str) -> None:
        if not text:
            return
        with self._cv:
            self._cv.wait_for(
                lambda: (
                    self._closed
                    or self._error is not None
                    or not self._chars
                    or self._chars + len(text) <= self._max_pending
                )
            )
            self._check_error()
            if self._closed:
                return
            self._parts.append(text)
            self._chars += len(text)
            if self._thread is None:
                ctx = copy_context()
                self._thread = threading.Thread(
                    target=ctx.run,
                    args=(self._run,),
                    name="agent-delta-writer",
                    daemon=True,
                )
                self._thread.start()
            self._cv.notify_all()

    def _check_error(self) -> None:
        if self._error is not None:
            raise self._error

    def _run(self) -> None:
        while True:
            with self._cv:
                self._cv.wait_for(lambda: self._closed or bool(self._parts))
                if self._closed:
                    return
                delay = self._last_started + self._interval - time.monotonic()
                if not self._force and self._chars < self._batch_chars and delay > 0:
                    self._cv.wait(timeout=delay)
                    continue
                text = "".join(self._parts)
                self._parts.clear()
                self._chars = 0
                self._writing = True
                self._last_started = time.monotonic()
                self._cv.notify_all()
            try:
                self._write(text)
            except BaseException as exc:
                with self._cv:
                    self._error = exc
                    self._writing = False
                    self._parts.clear()
                    self._chars = 0
                    self._cv.notify_all()
                return
            with self._cv:
                self._writing = False
                self._cv.notify_all()

    def flush(self, *, discard: bool = False) -> None:
        """Before any reset, note, tool event or completion, fence earlier writes."""
        with self._cv:
            if discard:
                self._parts.clear()
                self._chars = 0
                self._last_started = float("-inf")
            self._force = True
            self._cv.notify_all()
            try:
                self._cv.wait_for(
                    lambda: self._error is not None or (not self._parts and not self._writing)
                )
                self._check_error()
            finally:
                self._force = False
                self._cv.notify_all()

    def close(self) -> None:
        """Stop the writer after the last drain, without permitting late writes."""
        with self._cv:
            self._closed = True
            self._parts.clear()
            self._chars = 0
            self._cv.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join()
