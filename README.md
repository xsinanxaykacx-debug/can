# EXOR | CANORAN

EXOR DK live match, score, minute and odds collection with SQLite history,
historical similarity analysis, alarm evaluation and HTTP UI.

## Runtime boundaries

- `exor_dk_server.py`: application state, canonical match ingestion and process entrypoint.
- `ingestion/pipeline.py`: one stop-aware polling worker, canonical IDDAA dispatch and supplementary provider-response ingress.
- `ingestion/sportradar.py`: Sportradar Gismo normalization and supplementary stats/timeline persistence.
- `storage/sqlite.py`: SQLite schema, migrations and repository writes. `db.py` remains a compatibility import.
- `matcher/odds.py`: historical match similarity and odds movement algorithms.
- `analytics.py`: read-only aggregate/statistics queries.
- `api.py`: HTTP routes and request handling.
- `ui/pages.py`: static HTML pages.
- `event_bus.py`: server-sent event fan-out.

## Authoritative minute and odds path

`IDDAA REST fetch -> ingestion.pipeline.fetch_once -> exor_dk_server.ingest -> SQLite/JSON/UI`

The IDDAA event response is the canonical source for match identity, score,
minute and odds. The standalone WebSocket minute collector is archived and is
not launched by the application. Sportradar Gismo responses enrich the same
canonical match records with metadata, statistics and timeline events; they do
not create a second match feed.

The polling controller refuses to start a second worker while an earlier worker
is still alive, including while a stop request is being completed.

## Start

Run `EXOR_DK_BASLAT.bat` on Windows. The UI is served at
`http://127.0.0.1:8766`; use the UI's start control to begin IDDAA polling.

## Tests

Install `requirements-test.txt` and run:

`python -m pytest -q --import-mode=importlib tests/`

Both GitHub Actions workflows compile all maintained application packages,
run the full pytest suite, and check the embedded UI JavaScript.
