"""siakang — library for scraping Siakang Untirta over pure HTTP."""

from .client import (
    BASE,
    BIODATA_TABS,
    TABS,
    PARALLEL_DETAIL_WORKERS,
    SiakangAuthError,
    SiakangClient,
    SiakangError,
    SiakangNotFoundError,
    SiakangUpstreamError,
)
from .response import (
    CODE_NOT_FOUND,
    CODE_OK,
    CODE_SERVER_ERROR,
    CODE_UNAUTHORIZED,
    CODE_UPSTREAM,
    ApiResponse,
    api_response,
    success,
)

__all__ = [
    "SiakangClient",
    "SiakangError",
    "SiakangAuthError",
    "SiakangNotFoundError",
    "SiakangUpstreamError",
    "ApiResponse",
    "api_response",
    "success",
    "CODE_OK",
    "CODE_UNAUTHORIZED",
    "CODE_NOT_FOUND",
    "CODE_SERVER_ERROR",
    "CODE_UPSTREAM",
    "BASE",
    "BIODATA_TABS",
    "TABS",
    "PARALLEL_DETAIL_WORKERS",
]
