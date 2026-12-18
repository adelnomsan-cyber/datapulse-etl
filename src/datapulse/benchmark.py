"""100,000-line benchmark (DP-A6).

Measures wall-clock time, Python heap peak (``tracemalloc``) and process peak
RSS for a bounded-chunk import, then checks the database totals against the
fixture manifest. Numbers are recorded, not promised: the same command on
different hardware will differ.
"""

from __future__ import annotations

import resource
import tempfile
import time
import tracemalloc
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text

from datapulse.config import Settings
from datapulse.generate import FixtureSpec, generate_fixture
from datapulse.ingest import import_file


@dataclass(slots=True)
class BenchmarkResult:
    lines: int
    chunk_size: int
    elapsed_seconds: float
    peak_heap_mb: float
    peak_rss_mb: float
    rows_per_second: float
    outcome: dict[str, Any]
    checks: dict[str, Any]
    accurate: bool
    csv_path: str
    manifest: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "lines": self.lines,
            "chunk_size": self.chunk_size,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "peak_heap_mb": round(self.peak_heap_mb, 2),
            "peak_rss_mb": round(self.peak_rss_mb, 2),
            "rows_per_second": round(self.rows_per_second, 1),
            "outcome": self.outcome,
            "checks": self.checks,
            "accurate": self.accurate,
            "csv_path": self.csv_path,
        }


def run_benchmark(
    settings: Settings,
    *,
    lines: int = 100_000,
    chunk_size: int | None = None,
    seed: int = 42,
    workdir: str | Path | None = None,
    engine: Engine | None = None,
) -> BenchmarkResult:
    directory = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="datapulse-bench-"))
    directory.mkdir(parents=True, exist_ok=True)
    spec = FixtureSpec(
        seed=seed,
        lines=lines,
        invalid=max(5, lines // 100),
        duplicates=max(5, lines // 100),
        days=7,
        out_csv=directory / f"bench_sales_{lines}.csv",
    )
    manifest = generate_fixture(spec)
    effective = settings.with_chunk_size(chunk_size)

    tracemalloc.start()
    started = time.perf_counter()
    outcome = import_file(spec.out_csv, effective, engine=engine)
    elapsed = time.perf_counter() - started
    _, peak_heap = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    peak_rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    expected = manifest["expected"]
    owner = engine
    own_engine = False
    if owner is None:
        from datapulse.db import importer_engine

        owner = importer_engine(effective)
        own_engine = True
    try:
        with owner.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT count(*) AS lines,
                           count(DISTINCT transaction_id) AS transactions,
                           sum(line_net) AS net_revenue
                    FROM sales_lines
                    WHERE run_id = :rid
                    """
                ),
                {"rid": outcome.run_id},
            ).one()
    finally:
        if own_engine:
            owner.dispose()

    actual = {
        "accepted": row.lines,
        "transaction_count": row.transactions,
        "net_revenue": str(row.net_revenue),
    }
    checks = {
        "accepted": {"expected": expected["accepted"], "actual": actual["accepted"]},
        "transaction_count": {
            "expected": expected["transaction_count"],
            "actual": actual["transaction_count"],
        },
        "net_revenue": {"expected": expected["net_revenue"], "actual": actual["net_revenue"]},
        "duplicate": {"expected": expected["duplicate"], "actual": outcome.duplicate},
        "rejected": {"expected": expected["rejected"], "actual": outcome.rejected},
    }
    accurate = all(item["expected"] == item["actual"] for item in checks.values())

    return BenchmarkResult(
        lines=lines,
        chunk_size=effective.chunk_size,
        elapsed_seconds=elapsed,
        peak_heap_mb=peak_heap / (1024 * 1024),
        peak_rss_mb=peak_rss_kb / 1024,
        rows_per_second=outcome.source_rows / elapsed if elapsed > 0 else 0.0,
        outcome=outcome.as_dict(),
        checks=checks,
        accurate=accurate,
        csv_path=str(spec.out_csv),
        manifest=manifest,
    )
