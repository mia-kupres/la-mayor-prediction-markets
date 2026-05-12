"""Logging setup shared by command modules."""

from __future__ import annotations

import logging
import sys


DEFAULT_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def configure_logging(level: int | str = logging.INFO) -> None:
    """Configure process-level console logging once."""

    logging.basicConfig(
        level=level,
        format=DEFAULT_LOG_FORMAT,
        stream=sys.stderr,
        force=False,
    )


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
