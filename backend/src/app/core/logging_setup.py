"""Console logging for our own metadata-only loggers (visible in `docker compose logs`)."""

import logging


def console_logger(name: str) -> logging.Logger:
    """A logger that prints INFO lines to the console, once (safe to call on every import)."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)
    logger.propagate = False  # uvicorn's root handler would print each line a second time
    return logger
