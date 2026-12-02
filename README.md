# NetPulse API

A small modular FastAPI service for managing devices. Device and alert data are stored in the local SQLite database `netpulse.db` and persist across application restarts. The in-memory repository remains available for isolated service tests; no separate database server is required.

## Run

Install dependencies with `pip install -r requirements.txt`, then start the API from the project root:

```bash
python -m uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000/devices`; interactive documentation is at `http://127.0.0.1:8000/docs`.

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
