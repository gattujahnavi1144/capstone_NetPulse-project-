import json
import logging
from datetime import datetime

import structlog

from app import logging_config


def test_configure_logging_redacts_secrets_and_preserves_other_handlers(
    monkeypatch,
    capsys,
) -> None:
    app_logger = logging.getLogger("app")
    root_logger = logging.getLogger()
    uvicorn_logger = logging.getLogger("uvicorn.error")
    root_handlers = list(root_logger.handlers)
    uvicorn_handlers = list(uvicorn_logger.handlers)
    monkeypatch.setattr(app_logger, "handlers", [])
    monkeypatch.setattr(app_logger, "level", logging.NOTSET)
    monkeypatch.setattr(app_logger, "propagate", True)
    monkeypatch.setattr(logging_config, "_configured", False)

    logging_config.configure_logging()
    handler_count = len(app_logger.handlers)
    logging_config.configure_logging()
    structlog.get_logger("app.tests.logging").info(
        "redaction_demo",
        device_id="RTR-TEST",
        token="DEMO-DO-NOT-USE",
        API_KEY="FAKE-API-KEY",
    )

    output = capsys.readouterr().err.strip().splitlines()
    assert len(output) == 1
    event = json.loads(output[0])
    assert set(event) == {
        "event",
        "level",
        "timestamp",
        "device_id",
        "token",
        "API_KEY",
    }
    assert event["event"] == "redaction_demo"
    assert event["level"] == "info"
    assert event["device_id"] == "RTR-TEST"
    assert event["token"] == "***"
    assert event["API_KEY"] == "***"
    assert "DEMO-DO-NOT-USE" not in output[0]
    assert "FAKE-API-KEY" not in output[0]

    datetime.fromisoformat(event["timestamp"])
    assert handler_count == 1
    assert len(app_logger.handlers) == handler_count
    assert root_logger.handlers == root_handlers
    assert uvicorn_logger.handlers == uvicorn_handlers
