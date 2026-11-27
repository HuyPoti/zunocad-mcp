"""Single-Threaded Apartment (STA) worker thread for Windows OLE/COM operations.

Windows OLE/COM Automation servers like Photron Zuno RAPID CAD (`zwDrawCAD.Application`)
require calls to originate from a Single-Threaded Apartment initialized with
`pythoncom.CoInitialize()`. Meanwhile, `FastMCP` runs tools inside an `asyncio`
event loop or thread-pool workers. `STAWorker` guarantees that every COM call is
marshaled onto one dedicated STA OS thread, preventing `RPC_E_WRONG_THREAD` (0x8001010E).
"""

from __future__ import annotations

import asyncio
from concurrent.futures import Future
import functools
import logging
import queue
import threading
from typing import Any, Callable, Optional, TypeVar

logger = logging.getLogger("mcp_zunocad.sta_worker")

T = TypeVar("T")


class _WorkItem:
    """Internal queue item holding a callable and its result Future."""

    __slots__ = ("func", "args", "kwargs", "future")

    def __init__(
        self,
        func: Callable[..., Any],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        future: Future[Any],
    ) -> None:
        self.func = func
        self.args = args
        self.kwargs = kwargs
        self.future = future


class STAWorker:
    """Dedicated Single-Threaded Apartment worker for COM automation."""

    def __init__(self, name: str = "ZunoCAD-STA-Worker") -> None:
        self._name = name
        self._queue: queue.Queue[Optional[_WorkItem]] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._lock = threading.Lock()
        self._running = False
        self._com_initialized = False
        self._ready_event = threading.Event()

    @property
    def is_running(self) -> bool:
        """Return True if the dedicated STA thread is alive."""
        return self._running and self._thread is not None and self._thread.is_alive()

    @property
    def thread_id(self) -> Optional[int]:
        """Return the OS/Python thread identifier of the STA worker thread."""
        return self._thread_id

    @property
    def com_initialized(self) -> bool:
        """Return True if `pythoncom.CoInitialize()` succeeded on the worker thread."""
        return self._com_initialized

    def start(self) -> None:
        """Start the dedicated STA background thread if not already running."""
        with self._lock:
            if self.is_running:
                return
            self._ready_event.clear()
            self._running = True
            self._thread = threading.Thread(
                target=self._thread_loop,
                name=self._name,
                daemon=True,
            )
            self._thread.start()
        self._ready_event.wait(timeout=5.0)

    def stop(self, timeout: float = 5.0) -> None:
        """Gracefully stop the STA worker thread and uninitialize COM."""
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._queue.put(None)
            thread = self._thread
            self._thread = None

        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

    def _thread_loop(self) -> None:
        """Main loop executed inside the dedicated STA thread."""
        self._thread_id = threading.get_ident()
        pythoncom_mod = None
        try:
            import pythoncom  # type: ignore[import-untyped]

            pythoncom.CoInitialize()
            pythoncom_mod = pythoncom
            self._com_initialized = True
            logger.debug("STAWorker '%s' initialized COM on thread %s", self._name, self._thread_id)
        except ImportError:
            self._com_initialized = False
            logger.debug(
                "pywin32/pythoncom not installed; STAWorker '%s' running in mock/non-COM mode on thread %s",
                self._name,
                self._thread_id,
            )
        except Exception as exc:
            self._com_initialized = False
            logger.warning("Failed to initialize COM on STAWorker '%s': %s", self._name, exc)
        finally:
            self._ready_event.set()

        try:
            while True:
                item = self._queue.get()
                if item is None:
                    self._queue.task_done()
                    break

                if item.future.cancelled():
                    self._queue.task_done()
                    continue

                try:
                    result = item.func(*item.args, **item.kwargs)
                    item.future.set_result(result)
                except BaseException as exc:
                    item.future.set_exception(exc)
                finally:
                    self._queue.task_done()
        finally:
            if pythoncom_mod is not None and self._com_initialized:
                try:
                    pythoncom_mod.CoUninitialize()
                except Exception:
                    logger.debug("Error during pythoncom.CoUninitialize()", exc_info=True)
            self._com_initialized = False
            self._thread_id = None

    def submit(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
        """Submit a callable to be executed on the STA worker thread and return a Future."""
        if not self.is_running:
            self.start()

        # Re-entrant call optimization: if already inside the STA worker thread,
        # execute directly to avoid deadlocking on self-waits.
        if threading.get_ident() == self._thread_id:
            fut: Future[T] = Future()
            try:
                fut.set_result(func(*args, **kwargs))
            except BaseException as exc:
                fut.set_exception(exc)
            return fut

        future: Future[T] = Future()
        self._queue.put(_WorkItem(func, args, kwargs, future))
        return future

    def run_sync(
        self,
        func: Callable[..., T],
        *args: Any,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> T:
        """Execute `func(*args, **kwargs)` synchronously on the STA worker thread."""
        future = self.submit(func, *args, **kwargs)
        return future.result(timeout=timeout)

    async def run_async(
        self,
        func: Callable[..., T],
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """Execute `func(*args, **kwargs)` on the STA worker thread and await its result."""
        future = self.submit(func, *args, **kwargs)
        return await asyncio.wrap_future(future)


_global_sta_worker: Optional[STAWorker] = None
_global_lock = threading.Lock()


def get_sta_worker() -> STAWorker:
    """Return the singleton STAWorker instance, starting it if needed."""
    global _global_sta_worker
    with _global_lock:
        if _global_sta_worker is None:
            _global_sta_worker = STAWorker()
        if not _global_sta_worker.is_running:
            _global_sta_worker.start()
        return _global_sta_worker


def run_in_sta_sync(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a callable synchronously on the global STA worker thread."""
    return get_sta_worker().run_sync(func, *args, **kwargs)


async def run_in_sta(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a callable asynchronously on the global STA worker thread."""
    return await get_sta_worker().run_async(func, *args, **kwargs)


def sta_task(func: Callable[..., T]) -> Callable[..., Any]:
    """Decorator that dispatches a synchronous function onto the global STA worker.

    If called inside an async context or awaited, use `async def` tools with `await run_in_sta(...)`,
    or decorate synchronous tool handlers with `@sta_task`.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> T:
        return run_in_sta_sync(func, *args, **kwargs)

    return wrapper
