"""Unit tests for `STAWorker` (Single-Threaded Apartment COM worker queue)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading
import pytest

from mcp_zunocad.core.sta_worker import (
    STAWorker,
    get_sta_worker,
    run_in_sta,
    run_in_sta_sync,
    sta_task,
)


def test_sta_worker_lifecycle_and_thread_identity() -> None:
    """Verify STAWorker starts a dedicated background thread and executes all tasks on that single thread."""
    worker = STAWorker(name="Test-STA-Worker")
    assert not worker.is_running

    worker.start()
    try:
        assert worker.is_running
        assert worker.thread_id is not None
        assert worker.thread_id != threading.get_ident()

        observed_threads: set[int] = set()
        for i in range(15):
            tid, val = worker.run_sync(lambda x: (threading.get_ident(), x * 2), i)
            observed_threads.add(tid)
            assert val == i * 2

        assert len(observed_threads) == 1
        assert next(iter(observed_threads)) == worker.thread_id
    finally:
        worker.stop()
        assert not worker.is_running


def test_sta_worker_concurrent_submissions_serialize_on_one_thread() -> None:
    """Verify multiple caller threads submitting work concurrently all run on the single STA thread."""
    worker = STAWorker(name="Concurrent-STA-Worker")
    worker.start()
    try:
        def caller_job(idx: int) -> tuple[int, int]:
            return worker.run_sync(lambda v: (threading.get_ident(), v + 100), idx)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(caller_job, range(32)))

        assert len(results) == 32
        thread_ids = {tid for tid, _ in results}
        values = [val for _, val in results]
        assert thread_ids == {worker.thread_id}
        assert values == [i + 100 for i in range(32)]
    finally:
        worker.stop()


def test_sta_worker_reentrant_call_does_not_deadlock() -> None:
    """Verify calling `worker.run_sync` from inside the STA worker thread executes directly without deadlock."""
    worker = STAWorker(name="Reentrant-STA-Worker")
    worker.start()
    try:
        def outer() -> int:
            inner_val = worker.run_sync(lambda: 21)
            return inner_val * 2

        assert worker.run_sync(outer, timeout=2.0) == 42
    finally:
        worker.stop()


def test_sta_worker_exception_propagation() -> None:
    """Verify exceptions raised inside the STA worker propagate cleanly to the caller."""
    worker = STAWorker(name="Error-STA-Worker")
    worker.start()
    try:
        def boom() -> None:
            raise ValueError("simulated COM failure")

        with pytest.raises(ValueError, match="simulated COM failure"):
            worker.run_sync(boom)

        # Worker must remain healthy after an exception
        assert worker.run_sync(lambda: "recovered") == "recovered"
    finally:
        worker.stop()


def test_global_sta_helpers_and_async_execution() -> None:
    """Verify `run_in_sta_sync`, `@sta_task`, and `await run_in_sta(...)` execute on the global STA thread."""
    global_worker = get_sta_worker()
    assert global_worker.is_running

    sync_tid = run_in_sta_sync(threading.get_ident)
    assert sync_tid == global_worker.thread_id

    @sta_task
    def compute_in_sta(a: int, b: int) -> tuple[int, int]:
        return threading.get_ident(), a + b

    dec_tid, total = compute_in_sta(7, 8)
    assert dec_tid == global_worker.thread_id
    assert total == 15

    async def async_check() -> None:
        async_tid, res = await run_in_sta(lambda x, y: (threading.get_ident(), x * y), 6, 7)
        assert async_tid == global_worker.thread_id
        assert res == 42

    asyncio.run(async_check())
