# ADR 0001: strict CSV framing in the standard library, pandas for the rest

* Status: accepted
* Date: 2026-12-18

## Context

The importer must be robust against malformed input, and the specification asks
for pandas for transformation with bounded chunks. The obvious implementation
is `pandas.read_csv(..., chunksize=N)`.

While writing the acceptance tests, a row with **one extra field** showed what
that costs: pandas silently dropped the extra value (or, without
`index_col=False`, shifted the whole row by one column and produced a
plausible-looking but wrong record). A row with a missing field became an empty
string and was only caught later, by accident.

## Decision

Framing and field-count validation use the standard library `csv.reader`:

* the header is validated once (`E_HEADER_*` codes);
* every record must have exactly the eight contract fields, otherwise the run
  fails with a message naming the record number;
* complete chunks are handed to pandas as a `DataFrame` for the row loop.

Pandas still owns the chunk container and the aggregation path; it no longer
decides what counts as a well-formed record.

## Consequences

* A ragged file fails loudly instead of importing corrupted rows, which is what
  the acceptance matrix (DP-A4) asks for.
* Reading is somewhat slower than the pandas C parser; the 100k benchmark
  quantifies it in `docs/performance.md`.
* Field-count errors are fatal, not per-row rejections: a file whose structure
  is broken is not partially trusted. Row-level problems (bad quantity, unknown
  store, invalid timestamp) stay per-row rejections.
