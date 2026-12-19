"""Command line interface.

Contract from the specification::

    datapulse generate --seed 42             writes fixture CSV and expected totals manifest
    datapulse import FILE                    prints run ID and counts; nonzero exit on fatal error
    datapulse report --from DATE --to DATE   prints/exports a bounded aggregate result
    streamlit run dashboard/app.py           read-only visual dashboard
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Annotated, Any

import typer
from sqlalchemy import text

from datapulse import reports
from datapulse.benchmark import run_benchmark
from datapulse.config import ConfigError, load_settings
from datapulse.db import importer_engine, mask_url, report_engine
from datapulse.generate import FixtureSpec, generate_fixture
from datapulse.ingest import ImportFailure, import_file
from datapulse.preview import preview_csv
from datapulse.roles import DEFAULT_DASHBOARD_ROLE, DEFAULT_IMPORTER_ROLE, apply_roles

REPO_ROOT = Path(__file__).resolve().parents[2]

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="DataPulse: retail data quality pipeline (validate, deduplicate, report).",
)
db_app = typer.Typer(add_completion=False, no_args_is_help=True, help="Database maintenance.")
app.add_typer(db_app, name="db")


def _fail(message: str, code: int = 1) -> None:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code)


def _print_table(rows: list[dict[str, Any]], columns: list[str]) -> None:
    if not rows:
        typer.echo("  (no rows)")
        return
    widths = {
        column: max(len(column), *(len(str(row.get(column, ""))) for row in rows))
        for column in columns
    }
    typer.echo("  " + "  ".join(column.ljust(widths[column]) for column in columns))
    typer.echo("  " + "  ".join("-" * widths[column] for column in columns))
    for row in rows:
        typer.echo(
            "  " + "  ".join(str(row.get(column, "")).ljust(widths[column]) for column in columns)
        )


@app.command()
def generate(
    seed: int = typer.Option(42, help="Seed; the same seed always produces identical files."),
    lines: int = typer.Option(200, min=1, help="Number of valid sales lines."),
    invalid: int = typer.Option(5, min=0, help="Number of deliberately invalid rows."),
    duplicates: int = typer.Option(5, min=0, help="Number of exact duplicate rows."),
    days: int = typer.Option(7, min=1, help="Number of days the fixture spans."),
    start_date: str = typer.Option("2026-01-05", help="First fixture day (YYYY-MM-DD)."),
    out: Path = typer.Option(Path("fixtures/sample_sales.csv"), help="CSV output path."),
    manifest: Annotated[
        Path | None, typer.Option("--manifest", help="Manifest output path.")
    ] = None,
) -> None:
    """Write a deterministic fixture CSV and its expected totals manifest (DP-01)."""
    try:
        parsed_start = date.fromisoformat(start_date)
    except ValueError:
        _fail(f"--start-date must be YYYY-MM-DD, got {start_date!r}")
        return
    spec = FixtureSpec(
        seed=seed,
        lines=lines,
        invalid=invalid,
        duplicates=duplicates,
        days=days,
        start_date=parsed_start,
        out_csv=out,
        out_manifest=manifest,
    )
    result = generate_fixture(spec)
    typer.echo(f"fixture:  {out}")
    typer.echo(f"manifest: {spec.manifest_path()}")
    typer.echo(f"sha256:   {result['file_sha256']}")
    typer.echo(
        f"rows:     {result['rows']['total']} "
        f"(valid {result['rows']['valid']}, invalid {result['rows']['invalid']}, "
        f"duplicate {result['rows']['duplicate']})"
    )
    expected = result["expected"]
    typer.echo(
        f"expected: accepted {expected['accepted']}, duplicate {expected['duplicate']}, "
        f"rejected {expected['rejected']}, net revenue {expected['net_revenue']} EUR"
    )


@app.command("import")
def import_cmd(
    file: Annotated[Path, typer.Argument(help="CSV file to import.")],
    chunk_size: Annotated[
        int | None, typer.Option("--chunk-size", help="Rows per processing chunk.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Emit the result as JSON.")] = False,
) -> None:
    """Import one CSV file (DP-02, DP-03). Nonzero exit on a fatal error."""
    try:
        settings = load_settings().with_chunk_size(chunk_size)
        outcome = import_file(file, settings)
    except (ImportFailure, ConfigError) as exc:
        run_id = getattr(exc, "run_id", None)
        detail = f" (run {run_id})" if run_id else ""
        _fail(f"{exc}{detail}")
        return
    if as_json:
        typer.echo(json.dumps(outcome.as_dict(), indent=2, sort_keys=True))
        return
    typer.echo(f"run {outcome.run_id}: {outcome.status}")
    typer.echo(
        f"  rows={outcome.source_rows} accepted={outcome.accepted} "
        f"duplicate={outcome.duplicate} rejected={outcome.rejected}"
    )
    if outcome.skipped:
        typer.echo(f"  skipped: {outcome.error_message}")


@app.command("report")
def report_cmd(
    date_from: Annotated[str, typer.Option("--from", help="Start date (YYYY-MM-DD).")],
    date_to: Annotated[str, typer.Option("--to", help="End date (YYYY-MM-DD, inclusive).")],
    store: Annotated[str | None, typer.Option("--store", help="Filter by store ID.")] = None,
    top: Annotated[int, typer.Option("--top", help="Number of top products.")] = 5,
    export: Annotated[
        Path | None, typer.Option("--export", help="Write the result to a file.")
    ] = None,
    fmt: Annotated[
        str, typer.Option("--format", help="Output format: table, json or csv.")
    ] = "table",
) -> None:
    """Print or export a bounded aggregate report (DP-04)."""
    try:
        start = date.fromisoformat(date_from)
        end = date.fromisoformat(date_to)
    except ValueError:
        _fail("--from and --to must be YYYY-MM-DD")
        return
    if end < start:
        _fail("--to must not be before --from")
        return
    try:
        settings = load_settings(require_report=True)
        engine = report_engine(settings)
        result = reports.build_report(engine, start, end, store=store, top=top)
    except (ConfigError, ValueError) as exc:
        _fail(str(exc))
        return

    if fmt == "json":
        typer.echo(json.dumps(result, indent=2, sort_keys=True))
    elif fmt == "csv":
        target = export or Path("report.csv")
        reports.export_daily_csv(result["stores"], target)
        typer.echo(f"wrote {target}")
    else:
        typer.echo(f"Daily totals (UTC) {start} .. {end}")
        _print_table(
            result["daily"], ["sales_date", "net_revenue", "transaction_count", "line_count"]
        )
        typer.echo("")
        typer.echo("Top products")
        _print_table(result["top_products"], ["product_id", "name", "net_revenue", "quantity"])
        typer.echo("")
        typer.echo("Data quality")
        quality = result["quality"]
        typer.echo(
            f"  last successful import: {quality.get('last_successful_finished_at') or 'none'} "
            f"(run {quality.get('last_successful_run_id') or '-'})"
        )
        typer.echo(
            f"  runs={quality.get('total_runs')} completed={quality.get('completed_runs')} "
            f"failed={quality.get('failed_runs')} rejected={quality.get('total_rejected')} "
            f"rejection_rate={quality.get('rejection_rate')}"
        )
        _print_table(result["rejections"], ["error_code", "occurrences"])
        typer.echo("")
        typer.echo(f"Formula: {result['formula']}")
        typer.echo(f"Timezone: aggregation {result['timezone']}")

    if export and fmt != "csv":
        reports.export_json(result, export)
        typer.echo(f"wrote {export}")


@db_app.command("upgrade")
def db_upgrade(
    revision: Annotated[str, typer.Option("--revision", help="Target revision.")] = "head",
) -> None:
    """Run Alembic migrations against the admin (or importer) URL."""
    from alembic import command
    from alembic.config import Config

    url = os.environ.get("DATAPULSE_ADMIN_URL") or os.environ.get("DATAPULSE_IMPORTER_URL")
    if not url:
        _fail("set DATAPULSE_ADMIN_URL or DATAPULSE_IMPORTER_URL")
        return
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    config.attributes["db_url"] = url
    try:
        command.upgrade(config, revision)
    except Exception as exc:  # alembic raises a variety of errors
        _fail(f"migration failed: {exc}")
        return
    typer.echo(f"database at {mask_url(url)} upgraded to {revision}")


@db_app.command("roles")
def db_roles(
    importer_password: Annotated[
        str | None, typer.Option("--importer-password", envvar="DATAPULSE_IMPORTER_PASSWORD")
    ] = None,
    dashboard_password: Annotated[
        str | None, typer.Option("--dashboard-password", envvar="DATAPULSE_DASHBOARD_PASSWORD")
    ] = None,
    importer_role: Annotated[str, typer.Option("--importer-role")] = DEFAULT_IMPORTER_ROLE,
    dashboard_role: Annotated[str, typer.Option("--dashboard-role")] = DEFAULT_DASHBOARD_ROLE,
) -> None:
    """Create the importer and read-only dashboard roles (least privilege)."""
    if not importer_password or not dashboard_password:
        _fail("set DATAPULSE_IMPORTER_PASSWORD and DATAPULSE_DASHBOARD_PASSWORD")
        return
    url = os.environ.get("DATAPULSE_ADMIN_URL") or os.environ.get("DATAPULSE_IMPORTER_URL")
    if not url:
        _fail("set DATAPULSE_ADMIN_URL (a role that may create roles)")
        return
    from sqlalchemy import create_engine

    engine = create_engine(url, future=True)
    try:
        roles = apply_roles(
            engine,
            importer_password=importer_password,
            dashboard_password=dashboard_password,
            importer_role=importer_role,
            dashboard_role=dashboard_role,
        )
    except Exception as exc:
        _fail(f"role setup failed: {exc}")
        return
    typer.echo(
        f"roles ready: {roles['importer_role']} (read/write), {roles['dashboard_role']} (read-only)"
    )


@app.command("check")
def check_cmd(
    file: Annotated[Path, typer.Argument(help="CSV file to check.")],
    limit: Annotated[
        int, typer.Option("--limit", min=0, help="How many rejected rows to list.")
    ] = 8,
    as_json: Annotated[bool, typer.Option("--json", help="Emit the result as JSON.")] = False,
) -> None:
    """Dry run: report what importing FILE would do, without a database.

    Exit code 0 means the file can be imported (bad rows are reported, not
    fatal); exit code 1 means the file itself would be refused.
    """
    if not file.is_file():
        _fail(f"no such file: {file}")
        return
    settings = load_settings(require_database=False)
    result = preview_csv(
        file.read_text(encoding="utf-8", errors="replace"),
        max_column_length=settings.max_column_length,
        max_rows=settings.max_rows,
        max_parse_errors=settings.max_parse_errors,
    )
    if as_json:
        typer.echo(json.dumps(result.as_dict(), indent=2, sort_keys=True))
        if not result.importable:
            raise typer.Exit(1)
        return

    typer.echo(str(file))
    if not result.importable:
        _fail(f"this file would be refused: {result.fatal}")
        return
    typer.echo(f"  rows       {result.source_rows}")
    typer.echo(f"  accepted   {result.accepted}")
    typer.echo(f"  duplicate  {result.duplicate}  (same payload, skipped)")
    typer.echo(f"  conflict   {result.conflict}  (different payload, quarantined)")
    typer.echo(f"  rejected   {result.rejected}  (invalid row, quarantined)")
    typer.echo(
        f"  revenue    {result.net_revenue:,.2f} EUR over {result.transaction_count} transactions"
    )
    if result.rejection_counts:
        typer.echo("")
        typer.echo("Rejection reasons")
        _print_table(result.rejection_counts, ["code", "occurrences"])
    if limit and result.rejections:
        typer.echo("")
        typer.echo("Rejected rows")
        _print_table(
            [
                {"line": row.row_number, "code": row.code, "field": row.field or ""}
                for row in result.rejections[:limit]
            ],
            ["line", "code", "field"],
        )
    if result.daily:
        typer.echo("")
        typer.echo("Daily totals (UTC)")
        _print_table(result.daily, ["sales_date", "net_revenue", "transaction_count", "line_count"])
    typer.echo("")
    typer.echo("importable: yes" if result.clean else "importable: yes, with quarantined rows")


@app.command("benchmark")
def benchmark_cmd(
    lines: Annotated[int, typer.Option("--lines", help="Number of valid lines.")] = 100_000,
    chunk_size: Annotated[int | None, typer.Option("--chunk-size")] = None,
    workdir: Annotated[
        Path | None, typer.Option("--workdir", help="Where to write the fixture.")
    ] = None,
) -> None:
    """Generate, import and verify a 100k-line file; print timing and memory (DP-A6)."""
    try:
        settings = load_settings()
        result = run_benchmark(settings, lines=lines, chunk_size=chunk_size, workdir=workdir)
    except (ImportFailure, ConfigError) as exc:
        _fail(str(exc))
        return
    typer.echo(json.dumps(result.as_dict(), indent=2, sort_keys=True))
    if not result.accurate:
        typer.secho("accuracy check failed", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)


@app.command("ping")
def ping() -> None:
    """Check that the importer connection works."""
    try:
        settings = load_settings()
        engine = importer_engine(settings)
        with engine.connect() as conn:
            version = conn.execute(text("SHOW server_version")).scalar()
    except Exception as exc:
        _fail(f"database unreachable: {exc}")
        return
    typer.echo(f"ok: PostgreSQL {version} via {mask_url(settings.importer_url or '')}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
