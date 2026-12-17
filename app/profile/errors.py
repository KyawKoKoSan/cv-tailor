"""Client errors for CV intake."""


class IntakeError(Exception):
    """A CV file the API should reject with a client error."""

    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)
