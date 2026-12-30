# AGENTS.md

Python library scraping Siakang Untirta (Laravel + Livewire SIS) over pure HTTP. Managed with `uv`; Python 3.11+.

## Commands

```bash
uv run pytest -q                                # all tests (68, offline)
uv run pytest tests/test_client_flow.py -k name # single test
uv run python examples/scrape_schedule.py       # CLI examples (need real creds in .env)
npm run dev                                     # docs dev server (VitePress, run in docs/)
```

No lint/typecheck config exists — pytest is the only gate.

## Testing

- All tests are **fully offline**: `tests/conftest.py` provides `FakeResponse`/fake session handlers keyed on `(method, url-predicate)` routes. Never make real network calls in tests; extend the handler lists instead.
- To test a new client code path, add a matching route tuple (`("GET"/"POST", url_predicate, responder_fn)`) in the test's handler list — see `standard_login_handlers` in conftest for the happy-path login flow.

## Dummy data only

- Never use real student/personal data (real NIMs, names, IPKs, schedules, etc.) in source, tests, fixtures, docs, or examples. When copying an output shape, replace all values with clearly-fake placeholders (e.g. Nama `MAHASISWA CONTOH`, NIM `3337000001`, course `Mata Kuliah Satu`, student `STUDENT ONE`).
- This is the project's own practice and the documented convention; keep it whenever editing response shapes, docs, or fixtures.

## Gotchas

- `.env` at repo root holds real credentials (EMAIL/PASSWORD/SEMESTER). Never commit, print, or echo it.
- `.siakang_session_*.json` (from `SiakangClient(session_file=True)`) hold live login cookies — bearer credentials. Already gitignored; never print or commit them.
- The library **replays Livewire calls** rather than using a browser: parses `wire:snapshot` JSON from HTML via regex, POSTs property updates to `/livewire/update`, and reproduces `__lazyLoad` commits for detail pages/tabs (see `siakang/client.py`). Parsing is regex-based and brittle to upstream HTML changes — if a method breaks, suspect the page structure changed, not the logic.
- Login happens once in `SiakangClient.__enter__` (CSRF token from `/auth/login`, then POST credentials); all subsequent requests reuse that session's cookies. A failed login redirects back to `/auth/login` with HTTP 200 — status alone doesn't indicate failure.
- All `FetcherSession` creations pin `impersonate="chrome136"` — the bare `"chrome"` default now gets a 403 from Cloudflare on `/auth/login` (login dies with "CSRF token not found"). Don't drop the kwarg; re-check if the upstream default or fingerprinting changes.
- Cloudflare intermittently serves challenge pages (and 403s); `_get_page` and the login-page fetch each retry once after 1s. Preserve that behavior when touching fetch paths.
- Response shapes are stable by contract — don't break them casually: `get_detail`/`get_biodata` tabs always carry their data keys plus `error`/`error_type` (`None` on success, empty data on failure), raise `SiakangUpstreamError` when *every* requested tab fails, and raise `SiakangError` for unknown `tab_keys`. `get_schedule()` returns `[]` for an empty schedule; `get_schedule(detail=True)` reports per-course failures as `detail={url: None, header: {}, tabs: {}, error, error_type}` and raises only if all courses failed.
- Structured parsers use `None` for absent scalars (never `""`); generic table rows stay all-strings with dynamic snake_case keys derived from upstream headings. Biodata profile contact fields live under `contact` (not `detail` — that key means the full detail dict on schedule rows); `total_sks` is `int | None`, `ips` is `float | None`, both keys always present on biodata semester cards.
- `@api_response` envelope: base `SiakangError` → 500, unknown exceptions sanitised to `"Unexpected error"` — there is no 400 (`CODE_BAD_REQUEST` was removed; don't re-add it).
- Public API surface is re-exported in `siakang/__init__.py` (`__all__`) — add new public names there too.
