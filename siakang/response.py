"""ApiResponse envelope: {code, message, data} for every client call."""

from functools import wraps
from typing import Any

from .client import (
    SiakangAuthError,
    SiakangError,
    SiakangNotFoundError,
    SiakangUpstreamError,
)

CODE_OK = 200
CODE_UNAUTHORIZED = 401
CODE_NOT_FOUND = 404
CODE_SERVER_ERROR = 500
CODE_UPSTREAM = 502


class ApiResponse:
    def __init__(self, code: int, message: str, data: Any = None):
        self.code = code
        self.message = message
        self.data = data

    @property
    def ok(self) -> bool:
        return self.code == CODE_OK

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "data": self.data}

    def __repr__(self):
        return f"ApiResponse(code={self.code}, message={self.message!r})"


def success(data: Any = None, message: str = "Success") -> ApiResponse:
    return ApiResponse(CODE_OK, message, data)


def api_response(func):
    """Decorator: run a siakang call, return ApiResponse instead of raising."""

    @wraps(func)
    def wrapper(*args, **kwargs) -> ApiResponse:
        try:
            return success(func(*args, **kwargs))
        except SiakangAuthError as e:
            return ApiResponse(CODE_UNAUTHORIZED, str(e))
        except SiakangNotFoundError as e:
            return ApiResponse(CODE_NOT_FOUND, str(e))
        except SiakangUpstreamError as e:
            return ApiResponse(CODE_UPSTREAM, f"Siakang upstream failure — try again later ({e})")
        except SiakangError as e:  # base error = our misuse (e.g. client not open) -> 500
            return ApiResponse(CODE_SERVER_ERROR, f"Siakang client error: {e}")
        except Exception:  # noqa: BLE001 - never leak raw exceptions to consumers
            return ApiResponse(CODE_SERVER_ERROR, "Unexpected error")

    return wrapper
