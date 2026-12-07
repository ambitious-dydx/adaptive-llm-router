"""SQLite-backed per-model telemetry."""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelStats:
    model: str
    requests: int
    successes: int
    failures: int
    success_rate: float
    error_rate: float
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    total_cost_usd: float
    avg_cost_usd: float

    def as_dict(self) -> dict:
        return asdict(self)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


class TelemetryStore:
    """Stores one row per model attempt and computes simple summaries."""

    def __init__(
        self,
        path: str = ":memory:",
        max_rows: int = 100_000,
        prune_batch: int = 100,
    ) -> None:
        if path != ":memory:":
            Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._max_rows = max(1, int(max_rows))
        self._prune_batch = max(0, int(prune_batch))
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init()
        self._row_count = int(
            self._conn.execute("SELECT COUNT(*) FROM request_log").fetchone()[0]
        )

    def _init(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS request_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    model TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    latency_ms REAL NOT NULL,
                    cost_usd REAL NOT NULL,
                    error TEXT,
                    error_type TEXT,
                    fallback_index INTEGER NOT NULL DEFAULT 0,
                    canary INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_request_log_ts ON request_log(ts)")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_request_log_model ON request_log(model)"
            )

    def record(
        self,
        model: str,
        success: bool,
        latency_ms: float,
        cost_usd: float,
        error: str | None = None,
        error_type: str | None = None,
        fallback_index: int = 0,
        canary: bool = False,
        ts: float | None = None,
    ) -> int:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO request_log
                    (ts, model, success, latency_ms, cost_usd, error, error_type, fallback_index, canary)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts if ts is not None else time.time(),
                    model,
                    int(success),
                    float(latency_ms),
                    float(cost_usd),
                    error,
                    error_type,
                    int(fallback_index),
                    int(canary),
                ),
            )
            self._row_count += 1
            if self._row_count > self._max_rows + self._prune_batch:
                excess = self._row_count - self._max_rows
                self._conn.execute(
                    """
                    DELETE FROM request_log
                    WHERE id IN (
                        SELECT id FROM request_log ORDER BY id ASC LIMIT ?
                    )
                    """,
                    (excess,),
                )
                self._row_count = self._max_rows
            return int(cursor.lastrowid)

    def _rows(self, window_seconds: float | None = None) -> list[sqlite3.Row]:
        query = "SELECT * FROM request_log"
        params: tuple = ()
        if window_seconds is not None:
            query += " WHERE ts >= ?"
            params = (time.time() - window_seconds,)
        query += " ORDER BY id ASC"
        with self._lock:
            return list(self._conn.execute(query, params))

    def summary(self, window_seconds: float | None = None) -> dict[str, ModelStats]:
        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in self._rows(window_seconds):
            grouped.setdefault(row["model"], []).append(row)

        result: dict[str, ModelStats] = {}
        for model, rows in grouped.items():
            latencies = [float(r["latency_ms"]) for r in rows]
            costs = [float(r["cost_usd"]) for r in rows]
            successes = sum(1 for r in rows if r["success"])
            requests = len(rows)
            result[model] = ModelStats(
                model=model,
                requests=requests,
                successes=successes,
                failures=requests - successes,
                success_rate=successes / requests if requests else 0.0,
                error_rate=(requests - successes) / requests if requests else 0.0,
                avg_latency_ms=_mean(latencies),
                p50_latency_ms=_percentile(latencies, 0.5),
                p95_latency_ms=_percentile(latencies, 0.95),
                total_cost_usd=sum(costs),
                avg_cost_usd=_mean(costs),
            )
        return result

    def totals(self, window_seconds: float | None = None) -> dict:
        rows = self._rows(window_seconds)
        requests = len(rows)
        successes = sum(1 for r in rows if r["success"])
        latencies = [float(r["latency_ms"]) for r in rows]
        costs = [float(r["cost_usd"]) for r in rows]
        return {
            "requests": requests,
            "successes": successes,
            "failures": requests - successes,
            "success_rate": successes / requests if requests else 0.0,
            "total_cost_usd": sum(costs),
            "avg_cost_usd": _mean(costs),
            "avg_latency_ms": _mean(latencies),
            "p95_latency_ms": _percentile(latencies, 0.95),
        }

    def recent(self, limit: int = 50) -> list[dict]:
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM request_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
