"""Thread-safe event bus with optional async dispatch workers."""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Callable

LOG = logging.getLogger("oa.event_bus")


@dataclass(frozen=True)
class Event:
    event_type: str
    data: dict
    source: str | None
    ts: float
    event_id: str


@dataclass(frozen=True)
class Subscription:
    event_type: str
    subscription_id: str


class EventBus:
    """Simple publish/subscribe bus with sync or async dispatch."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        async_publish: bool = True,
        queue_size: int = 2048,
        worker_threads: int = 1,
    ) -> None:
        self.enabled = enabled
        self.async_publish = async_publish
        self._lock = threading.RLock()
        self._handlers: dict[str, dict[str, Callable[[Event], None]]] = {}
        self._stop_event = threading.Event()
        self._queue: queue.Queue[Event] | None = None
        self._workers: list[threading.Thread] = []
        self._metrics_lock = threading.Lock()
        self._published_count = 0
        self._dispatched_count = 0
        self._dropped_count = 0
        self._handler_error_count = 0

        if self.enabled and self.async_publish:
            self._queue = queue.Queue(maxsize=max(1, int(queue_size)))
            for idx in range(max(1, int(worker_threads))):
                worker = threading.Thread(target=self._worker_loop, name=f"event-bus-{idx}", daemon=True)
                worker.start()
                self._workers.append(worker)

    def subscribe(self, event_type: str, handler: Callable[[Event], None]) -> Subscription:
        subscription = Subscription(event_type=event_type, subscription_id=uuid.uuid4().hex)
        with self._lock:
            if event_type not in self._handlers:
                self._handlers[event_type] = {}
            self._handlers[event_type][subscription.subscription_id] = handler
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        with self._lock:
            handlers = self._handlers.get(subscription.event_type)
            if not handlers:
                return
            handlers.pop(subscription.subscription_id, None)
            if not handlers:
                self._handlers.pop(subscription.event_type, None)

    def publish(self, event_type: str, data: dict, source: str | None = None) -> None:
        if not self.enabled:
            return
        with self._metrics_lock:
            self._published_count += 1
        if self._stop_event.is_set():
            with self._metrics_lock:
                self._dropped_count += 1
            return
        event = Event(
            event_type=event_type,
            data=dict(data),
            source=source,
            ts=time.time(),
            event_id=uuid.uuid4().hex,
        )
        if self.async_publish and self._queue is not None:
            try:
                self._queue.put(event, timeout=0.05)
            except queue.Full:
                LOG.warning("event queue full, dropping event %s", event.event_type)
                with self._metrics_lock:
                    self._dropped_count += 1
            return
        self._dispatch(event)

    def publish_async(self, event_type: str, data: dict, source: str | None = None) -> None:
        self.publish(event_type=event_type, data=data, source=source)

    def stop(self) -> None:
        self._stop_event.set()
        if self._queue is not None:
            for _ in self._workers:
                try:
                    self._queue.put(
                        Event(event_type="__stop__", data={}, source="event_bus", ts=time.time(), event_id=""),
                        timeout=0.1,
                    )
                except queue.Full:
                    with self._metrics_lock:
                        self._dropped_count += 1
        for worker in self._workers:
            worker.join(timeout=2.0)
        self._workers.clear()

    def _worker_loop(self) -> None:
        assert self._queue is not None
        while not self._stop_event.is_set():
            try:
                event = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if event.event_type == "__stop__":
                return
            self._dispatch(event)

    def _dispatch(self, event: Event) -> None:
        with self._lock:
            handlers = list(self._handlers.get(event.event_type, {}).values())
        with self._metrics_lock:
            self._dispatched_count += 1
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                with self._metrics_lock:
                    self._handler_error_count += 1
                LOG.exception("event handler failed for %s", event.event_type)

    def stats(self) -> dict[str, int | bool]:
        queue_size = 0
        queue_maxsize = 0
        if self._queue is not None:
            queue_size = int(self._queue.qsize())
            queue_maxsize = int(self._queue.maxsize)
        with self._metrics_lock:
            return {
                "enabled": bool(self.enabled),
                "async_publish": bool(self.async_publish),
                "published_total": int(self._published_count),
                "dispatched_total": int(self._dispatched_count),
                "dropped_total": int(self._dropped_count),
                "handler_errors_total": int(self._handler_error_count),
                "queue_size": queue_size,
                "queue_maxsize": queue_maxsize,
                "worker_threads": int(len(self._workers)),
                "stopping": bool(self._stop_event.is_set()),
            }
