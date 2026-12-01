from __future__ import annotations


class IngestError(Exception):
    """Unusable input. `code` is stable for tests/UI, `hint` tells the user what to do next."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}
