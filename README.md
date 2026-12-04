# NetPulse API

A small modular FastAPI service for managing devices. Device and alert data are stored in the local SQLite database `netpulse.db` and persist across application restarts. The in-memory repository remains available for isolated service tests; no separate database server is required.

## Run

Install dependencies with `pip install -r requirements.txt`, then start the API from the project root:

```bash
python -m uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000/devices`; interactive documentation is at `http://127.0.0.1:8000/docs`.

## Device registration

Device types are reusable text categories of 1-16 characters after trimming. Type filters and summary choices compare categories case-insensitively while retaining a readable stored value. New registrations reject a device name that matches an existing name after trimming and case folding, with HTTP 409. Registration requests are serialized in SQLite so concurrent API requests cannot create the same normalized name.

The API trims surrounding whitespace from names, types, IP addresses, and statuses. Names (1-100 characters), types, and IPv4 address strings are required; blank values, wrong field types, invalid addresses, unknown statuses, and extra fields return HTTP 422 without saving data. IPv6 remains unsupported. Status defaults to `online` on registration and is required for status updates; only `online` and `offline` are accepted after trimming.

Device IDs retain their existing contract: an optional string of 1-64 characters, stored as supplied, or a generated UUID when omitted or null. IDs are not restricted to UUID format. Duplicate IDs return HTTP 409, and unknown devices return HTTP 404.

New databases include the unique expression index `uq_devices_normalized_name`. It compares names with Python's `strip().casefold()` through the deterministic SQLite function `netpulse_name_key`, registered on NetPulse SQLAlchemy connections. This also protects direct inserts and name updates; device types have no unique constraint. External SQLite write tools must register the same function; writes requiring it fail rather than bypassing the index when it is unavailable. SQLite's default `NOCASE` is not equivalent for Unicode names.

### Existing database migration

`create_all()` creates missing tables but does not add this index to an existing device table. Check an existing database explicitly:

```bash
python -m app.db.migrate_name_uniqueness --database netpulse.db
```

The default check opens the database read-only. Conflicts are reported with normalized names and device IDs, and exit code 2; no records are deleted, renamed, or overwritten. The inspected project database contains two `Lab-Switch-04` records, so its unique-name migration is blocked. Backend checks and serialized API registration remain active, but database-level name uniqueness is not installed there. Have the data owner review the conflicting IDs before authorizing any separate reconciliation; this migration does not resolve conflicts automatically.

Only for a conflict-free database, take a backup, stop writers, and run:

```bash
python -m app.db.migrate_name_uniqueness --database netpulse.db --apply
```

The migration rechecks conflicts under a SQLite write reservation and adds only the index. It is safe to rerun and leaves all device and alert records unchanged. Restart the API with the updated code before resuming writes. Database name/ID uniqueness failures use the same HTTP 409 responses as backend duplicate checks.

## Device status

Use the status selector in a device row to mark it online or offline. An online-to-offline transition creates an alert; sending offline again does not create another alert. The dashboard refreshes its inventory and counts after an update.

API status updates acquire a SQLite write reservation before reading the current status. Concurrent requests therefore cannot create duplicate alerts for the same transition. Device and alert writes commit or roll back together in the existing request transaction.

## Device analytics

`GET /analytics/devices` is a read-only endpoint returning device totals, counts grouped by type/status, total alerts, alerts per device (including zero-alert devices), devices with at least two alerts, and the ten latest alerts. Alert-to-device joins use `alerts.device_id` because the current SQLite schema has no declared foreign key. Latest alerts retain a null device name if an orphan alert is present; analytics does not alter records.

For a reversible Hands-on 7 alert demo, back up `netpulse.db` first, then run `python -m scripts.seed_demo_alerts --database netpulse.db`. The seed adds only alerts marked `[DEMO H7 ALERT ANALYTICS]`, references existing devices, and skips markers already present on reruns. Remove only those demo alerts with `python -m scripts.seed_demo_alerts --database netpulse.db --cleanup-demo`.

## Runtime model

Uvicorn is the ASGI server, and FastAPI is the ASGI application it runs. ASGI supports async endpoints such as the simulated probe. In this small lab, the async probe endpoint performs a synchronous SQLAlchemy lookup before awaiting the simulation; a synchronous database call can block the event loop. For production, prefer a synchronous `def` route for database work or move the blocking lookup to a worker thread. This differs from the older synchronous WSGI interface, which handles requests through a synchronous request/response model.

Structured log redaction is a last-resort safety net for exact top-level fields such as `token` and `password`. Developers must still avoid logging whole request/response bodies, personal data, and nested structures that may contain sensitive values; the redactor does not inspect nested objects.

## Request tracing

The middleware accepts `X-Request-ID` only when it is 1-64 letters, digits, underscores, or hyphens; otherwise it generates a UUID hex value. The selected ID is returned in the response header and added to structured events through structlog contextvars. `request_id` correlates one HTTP request and its events; `device_id` identifies a stored device and can appear across many different requests.

For example, one status transition can produce an event like:

```json
{"event":"device_status_changed","level":"info","timestamp":"2026-12-02T17:46:14Z","request_id":"lab-trace-401","device_id":"H4-RTR-401","status":"offline"}
```

`INFO` records successful workflow events and request completion, `WARNING` records handled domain errors such as 404/409, and `ERROR` records unexpected exceptions with a stack trace. Log only safe identifiers and operational metadata; never log credentials, request bodies, or personal data. Redaction remains a last-resort safety net, not permission to log sensitive content.

## Test

```bash
pytest
```
