"""Service-level exceptions mapped to HTTP status codes in app.main."""


class NotFoundError(Exception):
    """A requested resource does not exist (HTTP 404)."""
