"""Expected application errors with safe public messages."""


class AppError(Exception):
    """An error that can be shown without exposing server internals.

    `message` is a whole sentence. What differs from time to time is a {hole} in it, filled from `values`: so the sentence
    itself stays the same and can be translated.
    """

    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None, **values: object):
        self.template, self.values = message, values
        self.message = message.format(**values) if values else message
        super().__init__(self.message)
        self.status = status
        self.code = code
        self.headers = headers


class Conflict(AppError):
    """The target changed or already exists."""

    def __init__(self, message: str, current_hash: str | None = None, **values: object):
        super().__init__(409, "conflict", message, None, **values)
        self.current_hash = current_hash
