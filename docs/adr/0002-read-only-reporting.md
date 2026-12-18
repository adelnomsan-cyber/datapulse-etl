# ADR 0002: views plus `SECURITY DEFINER` functions for the read-only role

* Status: accepted
* Date: 2026-12-18

## Context

The dashboard must be read-only (DP-05, DP-A5), while the parameterized reports
need date and store filters. PostgreSQL offers three ways to let a restricted
role read aggregates:

1. grant `SELECT` on the base tables: simple, but the role can then read every
   column of every row, including `payload_hash` and run metadata;
2. grant `SELECT` on views only: clean, but a plain view cannot take
   parameters, so filtering has to happen in the client;
3. grant `EXECUTE` on functions: parameters work, but an ordinary
   (`SECURITY INVOKER`) function needs the caller to hold privileges on the
   underlying tables, which brings back option 1.

## Decision

Use the first two ideas where each fits:

* plain views for the unfiltered tiles, because a view runs with its owner's
  privileges and the dashboard role therefore needs no table grant;
* `STABLE SECURITY DEFINER` functions with `SET search_path = public, pg_temp`
  for the filtered reports, so the read-only role can pass parameters without
  holding `SELECT` on `sales_lines`.

The dashboard role gets `SELECT` on the five report views, `EXECUTE` on the
report functions, `USAGE` on the schema, and nothing else. `CREATE` on `public`
is revoked from both roles.

## Consequences

* DP-A5 is provable: `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE` and `CREATE TABLE`
  as the dashboard role all fail with `permission denied`.
* `SECURITY DEFINER` is a real risk surface, so every function pins
  `search_path` and lives in the same migration as the views; adding a function
  without that clause is a review error.
* Column-level restriction is coarse: a view exposes the columns it selects.
  The views select aggregates only, never `payload_hash` or row-level payloads.
