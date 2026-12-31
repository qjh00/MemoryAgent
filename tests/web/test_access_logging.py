from __future__ import annotations

import logging

from app.web.access_logging import PathOnlyAccessFormatter


def test_uvicorn_access_formatter_removes_raw_query() -> None:
    formatter = PathOnlyAccessFormatter(
        fmt='%(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
        use_colors=False,
    )
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=(
            "127.0.0.1:1234",
            "GET",
            "/search?q=SENSITIVE_SEARCH_QUERY&date_from=2026-12-13",
            "1.1",
            200,
        ),
        exc_info=None,
    )
    output = formatter.format(record)
    assert "/search" in output
    assert "SENSITIVE_SEARCH_QUERY" not in output
    assert "date_from" not in output
    assert "?" not in output
    # Formatting must not mutate the original record used by other handlers.
    assert "SENSITIVE_SEARCH_QUERY" in record.args[2]


def test_uvicorn_access_formatter_handles_path_without_query() -> None:
    formatter = PathOnlyAccessFormatter(
        fmt='%(client_addr)s - "%(request_line)s" %(status_code)s',
        use_colors=False,
    )
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:1234", "GET", "/inbox", "1.1", 200),
        exc_info=None,
    )
    output = formatter.format(record)
    assert '"GET /inbox HTTP/1.1"' in output
    assert "200" in output
