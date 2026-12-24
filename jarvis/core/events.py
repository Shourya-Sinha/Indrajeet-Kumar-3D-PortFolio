"""In-process event bus. The UI, the voice pipeline and the logs all follow the same stream."""

from __future__ import annotations

import asyncio
import itertools
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Event:
    seq: int
    ts: float
    type: str
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "ts": self.ts, "type": self.type, "data": self.data}


# High-rate events that are only useful live. They are never replayed after a reconnect.
EPHEMERAL = ("voice.level", "metrics.sample", "run.delta", "tool.output")


class Subscription:
    def __init__(self, bus: EventBus, prefixes: tuple[str, ...], maxsize: int) -> None:
        self._bus = bus
        self._prefixes = prefixes
        self._maxsize = maxsize
        self._items: deque[Event] = deque()
        self._ready = asyncio.Event()
        self._closed = False
        self.dropped = 0

    def _offer(self, event: Event) -> None:
        if self._closed or (self._prefixes and not event.type.startswith(self._prefixes)):
            return
        if len(self._items) >= self._maxsize:
            # A slow reader must never block the assistant. Drop live-only events first.
            for index, item in enumerate(self._items):
                if item.type in EPHEMERAL:
                    del self._items[index]
                    break
            else:
                self._items.popleft()
            self.dropped += 1
        self._items.append(event)
        self._ready.set()

    async def get(self) -> Event:
        while not self._items:
            if self._closed:
                raise asyncio.CancelledError
            self._ready.clear()
            await self._ready.wait()
        return self._items.popleft()

    def __aiter__(self) -> Subscription:
        return self

    async def __anext__(self) -> Event:
        if self._closed and not self._items:
            raise StopAsyncIteration
        return await self.get()

    def close(self) -> None:
        self._closed = True
        self._ready.set()
        self._bus._subs.discard(self)


class EventBus:
    def __init__(self, history: int = 800) -> None:
        self._seq = itertools.count(1)
        self._subs: set[Subscription] = set()
        self._history: deque[Event] = deque(maxlen=history)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, type: str, **data: Any) -> None:
        """Safe to call from any thread."""
        event = Event(next(self._seq), time.time(), type, data)
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is not loop:
                loop.call_soon_threadsafe(self._deliver, event)
                return
        self._deliver(event)

    def _deliver(self, event: Event) -> None:
        if event.type not in EPHEMERAL:
            self._history.append(event)
        for sub in tuple(self._subs):
            sub._offer(event)

    def subscribe(self, *prefixes: str, maxsize: int = 1000) -> Subscription:
        sub = Subscription(self, prefixes, maxsize)
        self._subs.add(sub)
        return sub

    def since(self, seq: int) -> list[Event] | None:
        """Events after `seq`, or None when the gap is too old to fill."""
        items = list(self._history)
        if not items:
            return []
        if seq < items[0].seq - 1:
            return None
        return [e for e in items if e.seq > seq]

    @property
    def last_seq(self) -> int:
        return self._history[-1].seq if self._history else 0
