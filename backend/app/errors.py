from __future__ import annotations


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}

    def detail(self) -> dict:
        body = {"code": self.code, "message": self.message}
        body.update(self.extra)
        return body
