# Errors & Responses

Wrap any call with the `api_response` decorator so consumers always receive the
same envelope — `{code, message, data}` — instead of raw exceptions.

```python
from siakang import SiakangClient, api_response

@api_response
def fetch_schedule(email: str, password: str, semester: str | None):
    with SiakangClient(email, password) as client:
        return client.get_schedule(semester=semester)

response = fetch_schedule("xxx@student.untirta.ac.id", "...", "20252")
response.ok            # True when code == 200
response.to_dict()     # {"code": ..., "message": ..., "data": ...}
```

## Envelope

| Field | Type | Description |
|---|---|---|
| `code` | `int` | Status code (see table) |
| `message` | `str` | Human-readable summary |
| `data` | any | The payload on success; `None` on failure |

## Error Codes

Error codes mirror HTTP semantics:

| Code | Exception | Meaning |
|---|---|---|
| 200 | — | Success |
| 401 | `SiakangAuthError` | Wrong credentials or expired session |
| 404 | `SiakangNotFoundError` | Requested semester does not exist |
| 500 | `SiakangError` (base) / any other exception | Client misuse (e.g. used without `with`) or unexpected internal error; messages for unknown exceptions are sanitised |
| 502 | `SiakangUpstreamError` | Siakang server failure or page structure changed |

The exception hierarchy:

```
SiakangError
├── SiakangAuthError        # 401
├── SiakangNotFoundError    # 404
├── SiakangUpstreamError    # 502 — HTTP failures, Cloudflare challenges,
│                           #      Livewire component mismatches
└── (base SiakangError)     # 500 — client misuse
```

For tabbed methods (`get_detail`, `get_biodata`) per-tab failures never reach
the decorator: they are reported inside each entry (`error` / `error_type`)
while the envelope stays 200 — unless *every* requested tab failed, in which
case the call raises `SiakangUpstreamError` (→ 502).

Catch `SiakangError` to handle every library-raised failure at once; catch the
subclasses when you need finer-grained behaviour.

Constants and a helper are exported from `siakang.response` (and the
`siakang` package): `CODE_OK=200`, `CODE_UNAUTHORIZED=401`,
`CODE_NOT_FOUND=404`, `CODE_SERVER_ERROR=500`, `CODE_UPSTREAM=502`, plus
`success(data, message="Success")`, which builds a 200 `ApiResponse`.
