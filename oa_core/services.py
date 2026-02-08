"""Thread-safe service registry with optional async execution."""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, Callable

LOG = logging.getLogger("oa.services")


@dataclass(frozen=True)
class _Service:
    name: str
    func: Callable[..., Any]
    description: str
    schema: dict | None


@dataclass
class _ServiceCall:
    service: _Service
    kwargs: dict[str, Any]
    future: Future


class ServiceRegistry:
    """Register and invoke named services across runtime components."""

    def __init__(self, *, async_call: bool = False, queue_size: int = 256, worker_threads: int = 1) -> None:
        self._lock = threading.RLock()
        self._services: dict[str, _Service] = {}
        self._async_call = async_call
        self._stop_event = threading.Event()
        self._workers: list[threading.Thread] = []
        self._queue: queue.Queue[_ServiceCall] | None = None
        self._metrics_lock = threading.Lock()
        self._calls_total = 0
        self._async_calls_total = 0
        self._completed_total = 0
        self._failed_total = 0
        self._dropped_total = 0

        if self._async_call:
            self._queue = queue.Queue(maxsize=max(1, int(queue_size)))
            for idx in range(max(1, int(worker_threads))):
                worker = threading.Thread(target=self._worker_loop, name=f"service-worker-{idx}", daemon=True)
                worker.start()
                self._workers.append(worker)

    def register(
        self,
        name: str,
        func: Callable[..., Any],
        *,
        description: str = "",
        schema: dict | None = None,
    ) -> None:
        with self._lock:
            if name in self._services:
                raise ValueError(f"service already registered: {name}")
            self._services[name] = _Service(name=name, func=func, description=description, schema=schema)

    def unregister(self, name: str) -> None:
        with self._lock:
            self._services.pop(name, None)

    def call(self, name: str, **kwargs: Any) -> Any:
        with self._lock:
            service = self._services.get(name)
        if service is None:
            raise KeyError(f"service not found: {name}")
        with self._metrics_lock:
            self._calls_total += 1
        try:
            result = service.func(**kwargs)
            with self._metrics_lock:
                self._completed_total += 1
            return result
        except Exception:
            with self._metrics_lock:
                self._failed_total += 1
            LOG.exception("service call failed: %s", name)
            raise

    def call_async(self, name: str, **kwargs: Any) -> Future:
        if self._stop_event.is_set():
            raise RuntimeError("services are stopping")
        with self._lock:
            service = self._services.get(name)
        if service is None:
            raise KeyError(f"service not found: {name}")
        future: Future = Future()
        with self._metrics_lock:
            self._async_calls_total += 1
        if not self._async_call or self._queue is None:
            try:
                future.set_result(self.call(name, **kwargs))
            except Exception as exc:
                future.set_exception(exc)
            return future
        try:
            self._queue.put(_ServiceCall(service=service, kwargs=kwargs, future=future), timeout=0.05)
        except queue.Full as exc:
            with self._metrics_lock:
                self._dropped_total += 1
            future.set_exception(RuntimeError("service queue full"))
            LOG.warning("service queue full, dropping async call for %s", name)
            raise RuntimeError("service queue full") from exc
        return future

    def list(self) -> list[dict]:
        with self._lock:
            items = sorted(self._services.values(), key=lambda item: item.name)
        return [{"name": s.name, "description": s.description, "schema": s.schema} for s in items]

    def stop(self) -> None:
        self._stop_event.set()
        if self._queue is not None:
            for _ in self._workers:
                try:
                    self._queue.put(
                        _ServiceCall(
                            service=_Service(name="__stop__", func=lambda **_: None, description="", schema=None),
                            kwargs={},
                            future=Future(),
                        ),
                        timeout=0.1,
                    )
                except queue.Full:
                    with self._metrics_lock:
                        self._dropped_total += 1
        for worker in self._workers:
            worker.join(timeout=2.0)
        self._workers.clear()

    def _worker_loop(self) -> None:
        assert self._queue is not None
        while not self._stop_event.is_set():
            job = self._queue.get()
            if job.service.name == "__stop__":
                return
            try:
                result = job.service.func(**job.kwargs)
                job.future.set_result(result)
                with self._metrics_lock:
                    self._completed_total += 1
            except Exception as exc:
                with self._metrics_lock:
                    self._failed_total += 1
                LOG.exception("async service call failed: %s", job.service.name)
                job.future.set_exception(exc)

    def stats(self) -> dict[str, int | bool]:
        queue_size = 0
        queue_maxsize = 0
        if self._queue is not None:
            queue_size = int(self._queue.qsize())
            queue_maxsize = int(self._queue.maxsize)
        with self._metrics_lock:
            return {
                "async_call": bool(self._async_call),
                "calls_total": int(self._calls_total),
                "async_calls_total": int(self._async_calls_total),
                "completed_total": int(self._completed_total),
                "failed_total": int(self._failed_total),
                "dropped_total": int(self._dropped_total),
                "queue_size": queue_size,
                "queue_maxsize": queue_maxsize,
                "worker_threads": int(len(self._workers)),
                "stopping": bool(self._stop_event.is_set()),
            }
