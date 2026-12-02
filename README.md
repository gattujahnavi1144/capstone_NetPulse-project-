# NetPulse API

A small modular FastAPI service for managing devices. Device and alert data are stored in process memory and shared across requests, but reset whenever the application restarts. No database persistence is configured.

## Run

Install dependencies with `pip install -r requirements.txt`, then start the API from the project root:

```bash
uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000/devices`; interactive documentation is at `http://127.0.0.1:8000/docs`.

## Test

```bash
pytest
```
