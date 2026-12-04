import logging
from threading import Lock

import structlog
from structlog.contextvars import merge_contextvars

_configured = False
_configuration_lock = Lock()
_SENSITIVE_FIELD_NAMES = frozenset(
    {"password", "token", "api_key", "authorization", "secret"}
)


def safe_device_id(device_id: object) -> str:
    value = str(device_id)
    return "".join(character for character in value if character.isprintable())[:64]


def redact_sensitive_fields(
    logger: object,
    method_name: str,
    event_dict: dict[str, object],
) -> dict[str, object]:
    for field_name in tuple(event_dict):
        if field_name.casefold() in _SENSITIVE_FIELD_NAMES:
            event_dict[field_name] = "***"
    return event_dict


def configure_logging(level: int = logging.INFO) -> None:
    global _configured

    with _configuration_lock:
        if _configured:
            return

        processors = [
            merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
        ]
        formatter = structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=processors,
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                redact_sensitive_fields,
                structlog.processors.JSONRenderer(),
            ],
        )

        app_logger = logging.getLogger("app")
        app_logger.setLevel(level)
        app_logger.propagate = False
        if not any(
            getattr(handler, "_netpulse_structlog_handler", False)
            for handler in app_logger.handlers
        ):
            handler = logging.StreamHandler()
            handler.setFormatter(formatter)
            handler._netpulse_structlog_handler = True
            app_logger.addHandler(handler)

        structlog.configure(
            processors=[
                *processors,
                structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
            ],
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=False,
        )
        _configured = True
