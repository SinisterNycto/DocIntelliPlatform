"""Logging setup that keeps private values out of the logs."""

import logging

# These log every request line at INFO: the Clerk membership URL carries a user id, and the
# fetcher's client logs the URL of every page it fetches.
_HTTP_LOGGERS = ("httpx", "httpcore", "httpx2")


def quiet_http_loggers() -> None:
    """Show only warnings and errors from the HTTP client libraries."""
    for name in _HTTP_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
