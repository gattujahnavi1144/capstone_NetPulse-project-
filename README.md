# NetPulse API

A small modular FastAPI service for managing devices. Device records are held in process memory and reset when the application restarts.

## Run

Install dependencies with `pip install -r requirements.txt`, then start the API from the project root:

```bash
uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000/api/v1/devices`; interactive documentation is at `http://127.0.0.1:8000/docs`.

## Test

```bash
pytest
```
