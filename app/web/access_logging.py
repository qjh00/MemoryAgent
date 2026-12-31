from __future__ import annotations

import copy
import logging

from uvicorn.logging import AccessFormatter


class PathOnlyAccessFormatter(AccessFormatter):
    """Uvicorn's default access line contains the raw query; never log it."""

    def formatMessage(self, record: logging.LogRecord) -> str:
        recordcopy = copy.copy(record)
        args = recordcopy.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            method = args[1] if len(args) > 1 else ""
            full_path = args[2]
            path_only = full_path.split("?", 1)[0]
            recordcopy.args = (args[0], method, path_only, *args[3:])
        return super().formatMessage(recordcopy)


def install_path_only_uvicorn_access_logging() -> None:
    """Keep uvicorn access logs useful without depending on CLI log config edits."""
    logger = logging.getLogger("uvicorn.access")
    for handler in logger.handlers:
        formatter = handler.formatter
        if isinstance(formatter, AccessFormatter) and not isinstance(
            formatter, PathOnlyAccessFormatter
        ):
            replacement = PathOnlyAccessFormatter(
                fmt=formatter._fmt,
                datefmt=formatter.datefmt,
                style=formatter._style._fmt[0] if formatter._style else "%",
                use_colors=getattr(formatter, "use_colors", None),
            )
            handler.setFormatter(replacement)
