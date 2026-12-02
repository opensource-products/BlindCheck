# Security

## Reporting a vulnerability

Please report security problems privately through GitHub's "Report a vulnerability" (Security tab) rather than
a public issue. We aim to acknowledge reports within 3 working days.

## What Blindcheck accesses

- **GitHub App permissions:** contents read, metadata read, issues/pull requests/checks write (`app.yml`).
- **Customer code:** read from a tarball in memory to extract the public interface and diff test and
  dependency files, then discarded. It's never stored and never executed on Blindcheck servers.
- **Hidden tests:** encrypted at rest (Fernet), handed to the customer's CI with a 10-minute token scoped to
  one verification, and deleted after the run.
- **Session transcripts** (optional): uploaded with an upload-only key and used for claim checking.

## Operating safely

- Outside dev mode the server refuses to start without `BLINDCHECK_TOKEN_SECRET` (32+ chars),
  `BLINDCHECK_VAULT_KEY` and `GITHUB_WEBHOOK_SECRET`.
- Self-hosted runners use repository-scoped keys (`BLINDCHECK_RUNNER_KEYS`); the global runner key is dev-only.
- Never put a runner key on a machine where a coding agent runs.
- Known trust limits are documented in `docs/phase1-spec.md`, section 7.
