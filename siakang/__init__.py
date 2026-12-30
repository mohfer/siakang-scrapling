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
from .response import ApiResponse, api_response

__all__ = [
    "SiakangClient",
    "SiakangError",
    "SiakangAuthError",
    "SiakangNotFoundError",
    "SiakangUpstreamError",
    "ApiResponse",
    "api_response",
    "BASE",
    "BIODATA_TABS",
    "TABS",
    "PARALLEL_DETAIL_WORKERS",
]
