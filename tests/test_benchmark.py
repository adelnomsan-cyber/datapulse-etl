"""DP-A6: 100k-line benchmark with recorded timing, memory and accuracy."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import Engine

from datapulse.benchmark import run_benchmark
from datapulse.config import Settings


@pytest.mark.benchmark
def test_100k_rows_are_processed_accurately(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    result = run_benchmark(
        settings, lines=100_000, chunk_size=20_000, workdir=tmp_path, engine=importer_engine
    )
    print(json.dumps(result.as_dict(), indent=2, sort_keys=True))

    assert result.accurate, result.checks
    assert result.outcome["status"] == "COMPLETED"
    assert result.outcome["accepted"] == 100_000
    assert result.outcome["rejected"] == 1_000
    assert result.outcome["duplicate"] == 1_000
    assert result.elapsed_seconds > 0
    # Sanity ceiling, not a performance promise: bounded chunking must keep the
    # Python heap far below the size of the file.
    assert result.peak_heap_mb < 1024
