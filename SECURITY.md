# Security policy

## Reporting a vulnerability

Report suspected vulnerabilities privately to **adelnomsan@gmail.com**.
Please include the affected version (release tag), a short reproduction and the
impact you observed. Do not open a public issue for an unfixed vulnerability.

Expected response: acknowledgement within 5 working days, assessment within 10.

## Supported versions

The latest release tag on `main` receives fixes. Older tags are not maintained.

## Scope notes

* DataPulse processes **synthetic** fixture data only. It must not be pointed at
  real customer, employee or applicant data.
* The dashboard is read-only and connects with a database role that holds
  `SELECT` on report views only; it must never be given write grants.
* Secrets are supplied through environment variables (`DATAPULSE_*`), never
  committed. See `.env.example` and `docs/threat-model.md`.
