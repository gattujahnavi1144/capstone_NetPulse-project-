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

## Test

```bash
pytest
```
