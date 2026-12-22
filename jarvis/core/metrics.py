"""Performance measurements. Recorded values only; nothing here is estimated."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from .db import Database, dumps

# name -> (label, unit, target or None)
CATALOG: dict[str, tuple[str, str, float | None]] = {
    "llm.ttft_ms": ("Time to first token", "ms", 1500),
    "llm.total_ms": ("Model response time", "ms", None),
    "llm.load_ms": ("Local model load time", "ms", None),
    "llm.switch_ms": ("Provider switch time", "ms", 250),
    "llm.tokens_per_s": ("Generation speed", "tok/s", None),
    "run.total_ms": ("Command total time", "ms", None),
    "run.route_ms": ("Intent routing", "ms", 20),
    "voice.stt_ms": ("Speech recognition", "ms", 2000),
    "voice.tts_ms": ("Speech synthesis per sentence", "ms", 800),
    "voice.answer_ms": ("From the end of speech to the spoken answer", "ms", 3000),
    "tool.ms": ("Tool execution", "ms", None),
    "model.load_ms": ("Speech model load time", "ms", None),
    "project.index_ms": ("Project index update", "ms", 2000),
    "search.ms": ("Web search", "ms", 3000),
    "scan.ms": ("Security scan", "ms", None),
    "loop.lag_ms": ("Event loop delay", "ms", 100),
    "llm.retry": ("Retried model requests", "count", None),
    "llm.failure": ("Failed model requests", "count", None),
}


class Metrics:
    def __init__(self, db: Database) -> None:
        self._db = db

    def record(self, name: str, value: float, **labels: Any) -> None:
        self._db.execute(
            "INSERT INTO metrics(ts,name,value,labels) VALUES(?,?,?,?)",
            (time.time(), name, float(value), dumps(labels) if labels else "{}"),
        )

    @contextmanager
    def timer(self, name: str, **labels: Any) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            self.record(name, (time.perf_counter() - start) * 1000, **labels)

    def summary(self, hours: float = 24) -> list[dict[str, Any]]:
        rows = self._db.query("SELECT name, value FROM metrics WHERE ts>? ORDER BY ts", (time.time() - hours * 3600,))
        groups: dict[str, list[float]] = defaultdict(list)
        for row in rows:
            groups[row["name"]].append(row["value"])
        out = []
        for name, (label, unit, target) in CATALOG.items():
            values = groups.get(name, [])
            entry: dict[str, Any] = {"name": name, "label": label, "unit": unit, "target": target, "count": len(values)}
            if values and unit != "count":
                ordered = sorted(values)
                entry.update(
                    last=round(values[-1], 2),
                    p50=round(ordered[len(ordered) // 2], 2),
                    p95=round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 2),
                )
            out.append(entry)
        return out

    def prune(self, days: int) -> None:
        self._db.execute("DELETE FROM metrics WHERE ts<?", (time.time() - days * 86400,))
