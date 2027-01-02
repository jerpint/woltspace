"""The access log says what was asked for, never what was said.

uvicorn writes one line for each request, with its whole address. An address can carry a person's own words (a
search, a quote, a caption), and the log is kept for a long time. So everything after the `?` is left out of
that line. The Lodge page sends words inside the request; this is for whatever does not.
"""

import logging


class NoQuery(logging.Filter):
    """Cuts each address in an access line at its `?`."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(a.split("?", 1)[0] if isinstance(a, str) and a.startswith("/") else a
                                for a in record.args)
        return True


def install() -> None:
    log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, NoQuery) for f in log.filters):
        log.addFilter(NoQuery())
