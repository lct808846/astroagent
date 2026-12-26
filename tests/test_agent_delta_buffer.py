import threading
import time

import pytest

from astroagent.agent_delta_buffer import AgentDeltaBuffer


def test_provider_can_continue_during_slow_durable_write():
    entered, release = threading.Event(), threading.Event()
    written = []

    def slow_write(text):
        entered.set()
        assert release.wait(3)
        written.append(text)

    buf = AgentDeltaBuffer(slow_write, interval=0.03)
    try:
        buf.append("第一段")
        assert entered.wait(1)
        # These provider chunks arrive while the database transaction is blocked.
        buf.append("第二段")
        buf.append("第三段")
        assert written == []
        release.set()
        buf.flush()
        assert "".join(written) == "第一段第二段第三段"
        assert len(written) == 2
    finally:
        release.set()
        buf.close()


def test_sparse_chunk_is_written_without_waiting_for_next_token():
    event = threading.Event()
    written = []

    def write(text):
        written.append(text)
        event.set()

    buf = AgentDeltaBuffer(write, interval=0.08)
    try:
        buf.append("甲")
        assert event.wait(1)
        event.clear()
        buf.append("乙")
        assert event.wait(1)
        assert written == ["甲", "乙"]
    finally:
        buf.close()


def test_reset_fences_inflight_write_and_discards_unwritten_text():
    started, release = threading.Event(), threading.Event()
    written = []

    def write(text):
        started.set()
        assert release.wait(3)
        written.append(text)

    buf = AgentDeltaBuffer(write, interval=0.3)
    try:
        buf.append("旧")
        assert started.wait(1)
        buf.append("尚未写入")
        reset_done = threading.Event()
        reset = threading.Thread(target=lambda: (buf.flush(discard=True), reset_done.set()))
        reset.start()
        assert not reset_done.wait(0.05)
        release.set()
        assert reset_done.wait(1)
        reset.join()
        written.append("RESET")
        buf.append("新")
        buf.flush()
        assert written == ["旧", "RESET", "新"]
    finally:
        release.set()
        buf.close()


def test_storage_failure_is_not_misreported_as_success():
    def write(_text):
        raise RuntimeError("synthetic storage failure")

    buf = AgentDeltaBuffer(write)
    try:
        buf.append("x")
        with pytest.raises(RuntimeError, match="synthetic storage failure"):
            buf.flush()
        with pytest.raises(RuntimeError):
            buf.append("y")
    finally:
        buf.close()


def test_close_prevents_late_chunks():
    written = []
    buf = AgentDeltaBuffer(written.append)
    buf.append("saved")
    buf.flush()
    buf.close()
    buf.append("late")
    assert written == ["saved"]


def test_large_stream_coalesces_without_truncation():
    written = []

    def write(text):
        time.sleep(0.003)
        written.append(text)

    buf = AgentDeltaBuffer(write, interval=0.08, batch_chars=128, max_pending_chars=256)
    text = "天文研究🚀" * 1000
    try:
        for ch in text:
            buf.append(ch)
        buf.flush()
        assert "".join(written) == text
        assert len(written) < len(text) // 10
    finally:
        buf.close()
