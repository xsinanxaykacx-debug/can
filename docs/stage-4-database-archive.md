# Stage 4 — Database and archive guarantees

## Implemented

- Match identity remains canonical through the existing `match_key` unique constraint and idempotent `upsert_match` path.
- Partial unique indexes continue to protect non-empty Iddaa `event_id` and Sportradar `sportradar_match_id` values when the legacy table has no duplicates.
- New insert/update triggers reject duplicate non-empty provider IDs even when an old database already contains legacy duplicates and therefore cannot receive the corresponding unique index. Existing rows are not merged, deleted, or rewritten by this migration.
- `minute_slots` remains one row per `(match_id, minute_key)`; its upsert updates the minute slot rather than creating duplicate minute rows.
- `odds_snapshots` remains a separate match-linked append-only history table.
- Added a composite snapshot-history index for `match_id + captured_at DESC + id DESC`. Existing minute lookup indexes are retained.
- Added database triggers that reject direct deletion of `matches` and `minute_slots`. Recursive triggers are enabled so SQLite replacement operations cannot silently bypass delete guards.
- Snapshot retention deletes only `odds_snapshots` older than the configured number of days. Invalid retention periods are rejected. The cleanup loop already runs at the configured interval (default 60 minutes) and retention period (default 7 days); it remains unchanged.

## Data-safety boundaries

- No migration merges, deletes, or rewrites existing match rows.
- No retention query targets `matches` or `minute_slots`.
- The existing foreign-key `ON DELETE CASCADE` declarations remain in the historical schema, but the new `BEFORE DELETE` guard on `matches` aborts parent deletion before cascade can run. A separate guard rejects direct minute-slot deletion.
- The legacy duplicate `event_id=3499485` case remains intentionally unresolved. New ingestion will continue to reject ambiguous identities rather than guessing which match row is canonical.

## Regression coverage added

- Repeated match upsert idempotency.
- Provider-ID duplicate rejection at the SQLite layer.
- Minute-slot upsert uniqueness.
- Parent-match deletion and direct minute-history deletion protection.
- Snapshot-only retention, including exact cutoff behavior and invalid retention inputs.
- `EXPLAIN QUERY PLAN` assertions for snapshot history and minute history indexes.
- Reopening an existing database and verifying schema guards/history persist.

## Verification status

The code and tests are committed on the existing `feat/stage-1-backup` branch. CI results are pending the pull request run. Do not treat this stage as accepted until the full regression workflow is green. No live `KAYITLAR/exor.db` was opened or modified by these changes.
