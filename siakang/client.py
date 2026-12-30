"""HTTP client for Siakang Untirta (Livewire calls replayed over plain HTTP)."""

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path

from scrapling.fetchers import FetcherSession
from scrapling.parser import Selector

BASE = "https://siakang.untirta.ac.id"

# Parallel detail fetches per get_schedule(detail=True). Higher (e.g. 8) is
# faster but trips Siakang's WAF (HTTP 520 / temporary block); 4 is the
# measured sweet spot (2.9x faster than sequential).
PARALLEL_DETAIL_WORKERS = 4

TIME_RE = re.compile(r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}")
TABS = ["rps_bahan_ajar", "peserta", "jurnal_perkuliahan", "rekap_jurnal_perkuliahan"]
BIODATA_TABS = ["biodata", "rwyt_akademik", "rwyt_registrasi", "kurikulum", "rencana_studi", "mbkm"]

class SiakangError(Exception):
    """Base error for all siakang failures."""


class SiakangAuthError(SiakangError):
    """Login failed or session no longer valid."""


class SiakangNotFoundError(SiakangError):
    """A requested resource (e.g. semester) does not exist."""


class SiakangUpstreamError(SiakangError):
    """The Siakang server returned an unexpected response."""


def _clean(el_or_str) -> str:
    """Collapse consecutive whitespace into single spaces."""
    if hasattr(el_or_str, "get_all_text"):
        el_or_str = el_or_str.get_all_text()
    return " ".join(str(el_or_str).split())


def _strip_tags(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _to_float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: str) -> int | None:
    m = re.search(r"\d+", value or "")
    return int(m.group()) if m else None


def _to_snake(key: str) -> str:
    """Snake-case a human heading, e.g. 'Wali Setuju' -> 'wali_setuju'."""
    words = re.findall(r"[A-Za-z0-9]+", key)
    return "_".join(words).lower()


_NIM_RE = re.compile(r"^(.*\S)\s+(\d{8,})$")


def _split_peserta_nim(tables: list[list[dict]]) -> list[list[dict]]:
    """Split 'Nama 3337000001' cells into nama/nim keys (nim right after nama)."""
    for table in tables:
        if not any("nim" in row for row in table):
            split = False
            for row in table:
                m = _NIM_RE.match(row.get("nama", ""))
                if m and m.group(2):
                    row["nama"] = m.group(1)
                    row["nim"] = m.group(2)
                    split = True
            if split and any("nama" in row for row in table):
                for row in table:
                    row.setdefault("nim", "")
        for i, row in enumerate(table):
            if "nama" in row and "nim" in row:
                keys = [k for k in row if k != "nim"]
                keys.insert(keys.index("nama") + 1, "nim")
                table[i] = {k: row[k] for k in keys}
    return tables


def _parse_tables(html: str) -> list[list[dict]]:
    """Extract every HTML table as a list of records."""
    tables = []
    for t in Selector(html).css("table"):
        headers = [_clean(th) for th in t.css("th")]
        # kurikulum rows put the course code in a <th> inside tbody, not a <td>
        rows = [
            [_clean(td) for td in tr.css("td, th")]
            for tr in t.css("tbody tr")
        ]
        rows = [r for r in rows if any(r)]
        records = [dict(zip([_to_snake(h) for h in headers], row)) for row in rows] if headers else [
            {"value": r[0]} for r in rows]
        if records:
            tables.append(records)
    return tables


def _parse_biodata_profile(html: str) -> dict:
    """Parse the biodata tab: profile card + labeled contact fields."""
    sel = Selector(html)
    card = sel.css(".col-lg-4 .card-body")
    card = card[0] if card else sel
    h4s = card.css("h4.mb-0")
    nim_ps = [p for p in card.css("p") if _clean(p).isdigit()]

    def _first(q):
        els = card.css(q)
        text = _clean(els[0]) if els else ""
        return text or None

    entry = {
        "nama": _clean(h4s[0]) if h4s else None,
        "nim": _clean(nim_ps[0]) if nim_ps else None,
        # ponytail: status text sits in a <b> whose selector may drift; None if changed
        "status": _first("p.my-2 b"),
        "prodi": _first("button.btn-danger"),
        "angkatan": _first("button.btn-success"),
        "dosen_wali": _first("p.font-13"),
        "contact": {},
    }
    for row in sel.css(".d-flex.align-items-start.mt-3"):
        strong, span = row.css("strong"), row.css("span.text-muted")
        if strong and span:
            entry["contact"][_to_snake(_clean(strong[0]))] = _clean(span[0])
    return entry


def _parse_biodata_cards(html: str) -> list[dict]:
    """Parse per-semester cards (heading + summary <p>s + one table each)."""
    sel = Selector(html)
    out = []
    for card in sel.css(".card"):
        h5s = card.css("h5")
        tables = card.css("table")
        if not h5s or not tables:
            continue
        m = re.search(r"Semester\s+(\S+)", _clean(h5s[0]))
        if not m:
            continue
        entry = {"semester": m.group(1), "total_sks": None, "ips": None}
        for p in card.css("p"):
            txt = _clean(p)
            if ":" not in txt:
                continue
            label, _, value = txt.partition(":")
            label, value = label.strip(), value.strip()
            if label.lower().startswith("total sks"):
                entry["total_sks"] = _to_int(value)
            elif label.lower() == "ips":
                entry["ips"] = _to_float(value)
        entry["rows"] = [r for t in _parse_tables(str(tables[0])) for r in t]
        out.append(entry)
    return out


def _empty_detail_tab(tab: str) -> dict:
    """Stable success shape per detail tab; 'error'/'error_type' start empty."""
    base = {"error": None, "error_type": None}
    if tab == "rps_bahan_ajar":
        return {**base, "sections": {}, "belum_rps": False}
    if tab == "jurnal_perkuliahan":
        return {**base, "pertemuan": [], "kuliah_id": None, "topik": None,
                "rps_materi": None, "rows": []}
    return {**base, "rows": []}


def _empty_biodata_tab(tab: str) -> dict:
    """Stable success shape per biodata tab; 'error'/'error_type' start empty."""
    base = {"error": None, "error_type": None}
    if tab == "biodata":
        return {**base, "nama": None, "nim": None, "status": None, "prodi": None,
                "angkatan": None, "dosen_wali": None, "contact": {}}
    if tab in ("rwyt_akademik", "kurikulum"):
        return {**base, "semesters": []}
    return {**base, "rows": []}


def _table_rows(html: str) -> list[dict]:
    """Flatten all tables in a fragment, dropping 'Data tidak tersedia' rows."""
    rows = [r for t in _split_peserta_nim(_parse_tables(html)) for r in t]
    # an empty table renders one placeholder cell ("Data tidak tersedia. ...")
    placeholder = re.compile(r"data tidak tersedia|tidak ada data|belum ada data")
    return [r for r in rows
            if not any(placeholder.search(str(v).strip().lower()) for v in r.values())]


def _parse_jurnal(html: str) -> list[dict]:
    """Parse the Jurnal table (attendance = the checked radio of each row)."""
    rows = []
    for tr in Selector(html).css("tbody tr"):
        tds = tr.css("td")
        if len(tds) < 5:
            continue
        checked = tr.css('input[type="radio"]:checked')
        status = ""
        if checked:
            radio_id = checked[0].attrib.get("id", "")
            for lbl in tr.css("label"):
                if lbl.attrib.get("for") == radio_id:
                    status = _clean(lbl)
                    break
        keterangan = _clean(tds[-1])
        rows.append({
            "no": _to_int(_clean(tds[0])),
            "nama": _clean(tds[1].css("h5")[0]) if tds[1].css("h5") else _clean(tds[1]),
            "nim": _clean(tds[1].css(".badge")[0]) if tds[1].css(".badge") else None,
            "status_registrasi": _clean(tds[2].css(".badge")[0]) if tds[2].css(".badge") else _clean(tds[2]),
            "status_kehadiran": status or None,
            "keterangan": keterangan or None,
        })
    return rows


def _parse_jurnal_meta(html: str) -> dict:
    """Extract the Jurnal tab's meeting picker, topic and RPS Materi selection."""
    sel = Selector(html)
    meta: dict = {"pertemuan": [], "kuliah_id": None, "topik": None, "rps_materi": None}

    p_sel = sel.css('select[wire\\:model\\.live="kuliah_id"]')
    if p_sel:
        meta["pertemuan"] = [{"id": o.attrib.get("value", ""), "label": _clean(o)}
                             for o in p_sel[0].css("option")]
        meta["kuliah_id"] = p_sel[0].css('option[selected]')[0].attrib.get("value", "") \
            if p_sel[0].css('option[selected]') else ""

    topik = sel.css('textarea[wire\\:model="topik"]')
    if topik:
        meta["topik"] = _clean(topik[0]) or None

    rps = sel.css('select[wire\\:model="rps_materi_id"] option[selected]')
    if rps:
        meta["rps_materi"] = _clean(rps[0]) or None
    return meta


def _parse_rps_sections(html: str) -> dict[str, list[dict]]:
    """Split the RPS tab into sections by its <h4 class=header-title> headings."""
    sections: dict[str, list[dict]] = {}
    parts = re.split(r'<h4[^>]*class="header-title"[^>]*>(.*?)</h4>', html, flags=re.S)
    for i in range(1, len(parts), 2):
        name = _to_snake(_strip_tags(parts[i]))
        body = parts[i + 1]
        if not name or name in sections:
            continue
        tables = _parse_tables(body)
        if Selector(body).css("table"):
            rows = [row for t in tables for row in t]
            # an empty table renders a single "Data tidak tersedia" placeholder row
            rows = [r for r in rows if "data tidak tersedia" not in _strip_tags(str(r)).lower()]
            sections[name] = rows
            continue
        records = [{"judul": _clean(a), "url": a.attrib.get("href", "")}
                   for a in Selector(body).css("a")]
        # each card carries a title link plus an icon-only download link; drop the empties
        records = [r for r in records if r["judul"]]
        if not records:
            text = _strip_tags(body)
            if text:
                records = [{"value": text}]
        sections[name] = records
    return sections


class SiakangClient:
    def __init__(self, email: str, password: str,
                 session_file: str | Path | bool | None = None):
        """Store credentials; session_file optionally persists login cookies."""
        self.email = email
        self.password = password
        self.session_file = session_file
        self._session = None
        self._semesters_cache: list[dict] | None = None

    # -- lifecycle ---------------------------------------------------------

    def _session_cookie_path(self) -> Path:
        if self.session_file is True:
            digest = hashlib.sha1(self.email.encode()).hexdigest()[:10]
            return Path(f".siakang_session_{digest}.json")
        return Path(self.session_file)

    def _restore_session(self) -> bool:
        """Try saved cookies; return True if they still authenticate."""
        try:
            cookies = json.loads(self._session_cookie_path().read_text())
            jar = self._session._curl_session.cookies
            for name, value in cookies.items():
                jar.set(name, value)
            r = self._session.get(f"{BASE}/dashboard/dashboard-akademik")
        except Exception:
            return False
        ok = r.status == 200 and "/auth/login" not in str(getattr(r, "url", ""))
        if ok:
            m = re.search(r'data-csrf="([^"]+)"', getattr(r, "html_content", ""))
            if m:
                self._csrf = m.group(1)
        return ok

    def _save_session(self):
        path = self._session_cookie_path()
        path.write_text(json.dumps(self._session._curl_session.cookies.get_dict()))
        try:
            path.chmod(0o600)
        except OSError:
            pass

    def __enter__(self):
        # ponytail: bare "chrome" impersonation gets a 403 from Cloudflare here;
        # pinned version works. Re-check if upstream fixes/default changes.
        self._session = FetcherSession(impersonate="chrome136").__enter__()
        self._csrf = ""
        try:
            if self.session_file and self._restore_session():
                return self
            # login page can hit a transient Cloudflare 403; retry once like _get_page
            page = self._session.get(f"{BASE}/auth/login")
            tokens = page.css('input[name="_token"]')
            if not tokens:
                import time as _time
                _time.sleep(1)
                page = self._session.get(f"{BASE}/auth/login")
                tokens = page.css('input[name="_token"]')
            if not tokens:
                raise SiakangUpstreamError("Failed to open login page (CSRF token not found)")
            self._session.post(
                f"{BASE}/auth/login",
                data={"_token": tokens[0].attrib["value"], "email": self.email, "password": self.password},
            )
            r = self._session.get(f"{BASE}/dashboard/dashboard-akademik")
            # a failed login lands back on the login page with HTTP 200
            if r.status != 200 or "auth/login" in str(getattr(r, "url", "")):
                raise SiakangAuthError("Login failed — check email/password")
            if self.session_file:
                self._save_session()
        except SiakangError:
            self._session.__exit__(None, None, None)  # don't leak the session
            raise
        return self

    def __exit__(self, *exc):
        if self._session is not None:
            return self._session.__exit__(*exc)
        return False

    # -- low level -----------------------------------------------------------

    @staticmethod
    def _resp_status(resp) -> int:
        """HTTP status from a scrapling Response."""
        return resp.status

    @staticmethod
    def _resp_text(resp) -> str:
        """Body text from a scrapling Response."""
        body = resp.body
        if isinstance(body, bytes):
            return body.decode()
        return resp.html_content

    def _get_page(self, url: str, referer: str, session=None) -> str:
        if self._session is None:
            raise SiakangError("Client is not open — use 'with SiakangClient(...) as client:'")
        sess = session or self._session
        raw = ""
        for attempt in (1, 2):  # Cloudflare occasionally interjects a challenge page; retry once
            r = sess.get(url, headers={"referer": referer})
            if r.status != 200:
                raise SiakangUpstreamError(f"HTTP {r.status} on {url}")
            raw = r.html_content
            landed_on_login = "/auth/login" in str(getattr(r, "url", ""))
            challenged = "challenge-platform" in raw[:5000]
            if not landed_on_login and not challenged:
                break
            if attempt == 2:
                raise SiakangUpstreamError(f"Repeated challenge / session redirect while fetching {url}")
            import time as _time
            _time.sleep(1)
        m = re.search(r'data-csrf="([^"]+)"', raw)
        if m:
            self._csrf = m.group(1)
        return raw

    @staticmethod
    def _wire_snapshots(raw: str) -> list[str]:
        # Livewire picks the attribute delimiter based on content (double quotes
        # inside the JSON force single-quoted attributes), so match either.
        pairs = re.findall(r'wire:snapshot=(["\'])(.*?)\1', raw, re.S)
        return [unescape(value) for _, value in pairs]

    @staticmethod
    def _lazy_load_markers(raw: str) -> dict[int, str]:
        """Map each __lazyLoad trigger position to its base64 mount params."""
        return {m.start(): m.group(1)
                for m in re.finditer(r'__lazyLoad\((?:&#039;|&quot;|[\x27\x22])([A-Za-z0-9+/=]+)(?:&#039;|&quot;|[\x27\x22])\)', raw)}

    def _hydrate_lazy(self, url: str, segment: str, depth: int = 0,
                      session=None, token: str | None = None, owner: str | None = None) -> dict[str, str]:
        """Run __lazyLoad commits for lazy components in a fragment; {name: html}."""
        rendered = {}
        if depth > 4 or not segment:
            return rendered

        comps = [
            (m.start(), json.loads(unescape(m.group(2)))["memo"]["name"], unescape(m.group(2)))
            for m in re.finditer(r'wire:snapshot=(["\'])(.*?)\1', segment, re.S)
        ]
        for lpos, b64 in self._lazy_load_markers(segment).items():
            owner_name = owner_sn = None
            for pos, name, sn in comps:
                if pos < lpos:
                    owner_name, owner_sn = name, sn
                else:
                    break
            if not owner_sn or (owner and owner_name != owner):
                continue
            try:
                child_html = self._wire_commit(
                    url, owner_sn, calls=[{"method": "__lazyLoad", "params": [b64]}],
                    session=session, token=token,
                )
            except SiakangUpstreamError:
                # one broken component must not sink the whole page
                continue
            # the fresh render may contain another level of lazy components
            parts = [child_html]
            parts.extend(self._hydrate_lazy(url, child_html, depth + 1, session=session, token=token).values())
            prev = rendered.get(owner_name)
            rendered[owner_name] = "\n".join([prev, *parts]) if prev else "\n".join(parts)
        return rendered

    def _wire_commit(self, url: str, snapshot: str, updates: dict | None = None,
                     calls: list | None = None, session=None, token: str | None = None,
                     return_snapshots: bool = False) -> str | tuple[str, dict[str, str]]:
        """POST one Livewire component update; return its rendered html."""
        payload = {
            "_token": token if token is not None else getattr(self, "_csrf", ""),
            "components": [{
                "snapshot": snapshot,
                "updates": updates or {},
                "calls": calls or [],
            }],
        }
        resp = (session or self._session).post(
            f"{BASE}/livewire/update",
            json=payload,
            headers={"referer": url, "X-CSRF-TOKEN": payload["_token"]},
        )
        if self._resp_status(resp) != 200:
            raise SiakangUpstreamError(f"livewire/update HTTP {self._resp_status(resp)}")
        comps = json.loads(self._resp_text(resp))["components"]
        html = "\n".join(c["effects"].get("html", "") for c in comps)
        if return_snapshots:
            snaps = {json.loads(c["snapshot"])["memo"]["name"]: c["snapshot"] for c in comps}
            return html, snaps
        return html

    def _wire_update(self, url: str, snapshots: list[str], updates_list: list[dict],
                     session=None) -> dict[str, str]:
        """POST /livewire/update. Returns {component name: rendered html}."""
        payload = {
            "_token": getattr(self, "_csrf", ""),
            "components": [
                {"snapshot": sn, "updates": upd, "calls": []}
                for sn, upd in zip(snapshots, updates_list)
            ],
        }
        resp = (session or self._session).post(
            f"{BASE}/livewire/update",
            json=payload,
            headers={"referer": url, "X-CSRF-TOKEN": payload["_token"]},
        )
        if self._resp_status(resp) != 200:
            raise SiakangUpstreamError(f"livewire/update HTTP {self._resp_status(resp)}")
        return {
            json.loads(c["snapshot"])["memo"]["name"]: c["effects"].get("html", "")
            for c in json.loads(self._resp_text(resp))["components"]
        }

    # -- semesters -------------------------------------------------------------

    def list_semesters(self) -> list[dict]:
        """All semesters as [{code, name, id, active}], cached per client."""
        if self._semesters_cache is None:
            self._semesters_cache = self._fetch_semesters()
        return [dict(s) for s in self._semesters_cache]

    def _fetch_semesters(self) -> list[dict]:
        semesters = []
        url = f"{BASE}/dashboard/list-semester"
        current_page = 1
        seen = set()
        while url and url not in seen:
            seen.add(url)
            raw = self._get_page(url, f"{BASE}/dashboard")
            html = Selector(raw)
            for card in html.css(".card-body"):
                titles = card.css("h5.card-title")
                links = [a for a in card.css('a[href*="change-semester"]')]
                if not (titles and links):
                    continue
                kode_els = card.css("p.card-text")
                mk = re.search(r"#(\d+)", kode_els[0].text if kode_els else "")
                mu = re.search(r"change-semester/([\w-]+)", links[0].attrib.get("href", ""))
                semesters.append({
                    "code": mk.group(1) if mk else None,
                    "name": _clean(titles[0]),
                    "id": mu.group(1) if mu else None,
                    "active": bool(card.css(".bi-check2-circle")),
                })

            # only follow pagination links pointing past the current page
            nxt = None
            for a in html.css('.pagination a[href*="list-semester?page="]'):
                m = re.search(r"page=(\d+)", a.attrib.get("href", ""))
                if m and int(m.group(1)) > current_page:
                    nxt, next_num = a.attrib["href"], int(m.group(1))
                    break
            if nxt:
                url, current_page = nxt, next_num
            else:
                url = None
        return semesters

    # -- grades ---------------------------------------------------------------

    def _select_semester(self, semester: str):
        """Switch the session to a semester code, raising if it doesn't exist."""
        target = next((s for s in self.list_semesters() if s["code"] == semester), None)
        if not target:
            raise SiakangNotFoundError(f"Semester {semester} not found")
        self._session.get(
            f"{BASE}/dashboard/change-semester/{target['id']}",
            headers={"referer": f"{BASE}/dashboard/list-semester"},
        )

    def get_grades(self, semester: str | None = None) -> dict:
        """Study results (ip/ipk/courses) from /hasil-studi for a semester."""
        if semester is not None:
            self._select_semester(semester)

        raw = self._get_page(f"{BASE}/hasil-studi", f"{BASE}/dashboard/dashboard-akademik")
        html = Selector(raw)

        courses = []
        for t in html.css("table"):
            headers = [_clean(th).lower() for th in t.css("th")]
            if "nilai" not in headers:
                continue
            for tr in t.css("tbody tr"):
                cells = [_clean(td) for td in tr.css("td")]
                if len(cells) < 6 or not cells[0].isdigit():
                    continue  # skip the IP/IPK summary rows inside tbody
                m = re.match(r"(.+?) \(([A-Z]+\d+)\) (\d+) SKS", cells[2])
                courses.append({
                    "no": int(cells[0]),
                    "schedule_code": cells[1] or None,
                    "name": m.group(1) if m else cells[2],
                    "code": m.group(2) if m else None,
                    "credits": int(m.group(3)) if m else None,
                    "lecturers": [p.strip() for p in re.split(r"\s*\d+\.\s*", cells[3]) if p.strip()],
                    "score": _to_float(cells[4]),
                    "letter": cells[5] or None,
                })

        ip_m = re.search(r"IP\s*:\s*<span>([^<]*)</span>", raw)
        ipk_m = re.search(r"IPK\s*:\s*<span>([^<]*)</span>", raw)
        return {
            "ip": _to_float(ip_m.group(1)) if ip_m else None,
            "ipk": _to_float(ipk_m.group(1)) if ipk_m else None,
            "courses": courses,
        }

    # -- schedule ---------------------------------------------------------------

    def get_schedule(self, semester: str | None = None, detail: bool = False) -> list[dict]:
        """Class schedule rows; detail=True also fetches each course detail page."""
        if semester is not None:
            self._select_semester(semester)

        raw = self._get_page(f"{BASE}/jadwal_perkuliahan", f"{BASE}/dashboard/dashboard-akademik")
        names = {}
        for sn in self._wire_snapshots(raw):
            d = json.loads(sn)
            names[d["memo"]["name"]] = sn
        missing = [n for n in ("jadwal.toggle-jadwal", "mahasiswa.jadwal-mahasiswa") if n not in names]
        if missing:
            raise SiakangUpstreamError(f"Livewire components changed / not found: {missing}")

        # switch the page to list view via direct Livewire property updates
        html_map = self._wire_update(
            f"{BASE}/jadwal_perkuliahan",
            [names["jadwal.toggle-jadwal"], names["mahasiswa.jadwal-mahasiswa"]],
            [{"selected": "card"}, {"mode": "card"}],
        )
        courses = self._parse_cards(Selector(html_map["mahasiswa.jadwal-mahasiswa"]))

        if detail:
            courses = self._enrich_with_details(courses)

        return courses

    def _enrich_with_details(self, courses: list[dict]) -> list[dict]:
        """Attach a 'detail' key per course, fetching detail pages in parallel."""
        def _safe(session=None):
            def one(course: dict) -> dict:
                sid = course["schedule_id"]
                if not sid:
                    return {"url": None, "header": {}, "tabs": {},
                            "error": "missing schedule_id", "error_type": "SiakangNotFoundError"}
                try:
                    return self._get_detail(sid, session=session)
                except Exception as e:  # one failed course must not sink the schedule
                    return {"url": None, "header": {}, "tabs": {},
                            "error": str(e), "error_type": type(e).__name__}
            return one

        if len(courses) <= 1:
            for c in courses:
                c["detail"] = _safe()(c)
            return courses

        cookies = self._session._curl_session.cookies.get_dict()

        def fetch(course: dict) -> dict:
            sess = FetcherSession(impersonate="chrome136").__enter__()
            try:
                for name, value in cookies.items():
                    sess._curl_session.cookies.set(name, value)
                return _safe(session=sess)(course)
            finally:
                sess.__exit__(None, None, None)

        with ThreadPoolExecutor(max_workers=min(PARALLEL_DETAIL_WORKERS, len(courses))) as ex:
            for course, detail in zip(courses, ex.map(fetch, courses)):
                course["detail"] = detail
        # ponytail: if every course failed the schedule is useless; raise so the envelope maps it
        if courses and all(c["detail"].get("error") for c in courses):
            first = next(c["detail"] for c in courses if c["detail"].get("error"))
            raise SiakangUpstreamError(
                f"All {len(courses)} course details failed (first: {first['error']})")

        return courses

    def get_detail(self, schedule_id: str, tab_keys: list[str] | None = None,
                   kuliah_id: str | None = None) -> dict:
        """One course detail page: header card + selected tabs (default all)."""
        return self._get_detail(schedule_id, tab_keys=tab_keys, kuliah_id=kuliah_id)

    def _get_detail(self, schedule_id: str, tab_keys: list[str] | None = None,
                    kuliah_id: str | None = None, session=None) -> dict:
        # private worker; `session` is internal plumbing for parallel fetches
        if tab_keys is not None:
            unknown = [t for t in tab_keys if t not in TABS]
            if unknown:
                raise SiakangError(f"Unknown detail tab(s): {unknown}. Valid: {TABS}")
        href = f"{BASE}/jadwal_perkuliahan/detail/{schedule_id}"
        raw = self._get_page(href, f"{BASE}/jadwal_perkuliahan", session=session)

        snaps = {}
        for sn in self._wire_snapshots(raw):
            d = json.loads(sn)
            snaps[d["memo"]["name"]] = sn
        if "pengajaran.manajemen-kuliah" not in snaps:
            raise SiakangUpstreamError("Livewire component changed / not found: pengajaran.manajemen-kuliah")

        # header & participants are lazy components; run their __lazyLoad commits
        rendered = self._hydrate_lazy(href, raw, session=session)
        header_html = rendered.get("pengajaran.detail-kuliah", "")
        peserta_html = rendered.get("jadwal.peserta", "")

        header = {}
        for part in re.split(r"<h5[^>]*>", header_html)[1:]:
            m = re.match(r"(.*?)</h5>(.*)", part, re.S)
            if not m:
                continue
            key = _to_snake(_strip_tags(m.group(1)))
            value = _strip_tags(re.split(r"<h5|</div>", m.group(2))[0])
            if key:
                header[key] = value

        tabs = {}
        for tab in (TABS if tab_keys is None else tab_keys):
            entry = _empty_detail_tab(tab)
            try:
                resp = self._wire_update(href, [snaps["pengajaran.manajemen-kuliah"]],
                                         [{"active_menu": tab}], session=session)
                html = resp.get("pengajaran.manajemen-kuliah", "")

                if tab == "peserta":
                    content_html = peserta_html
                elif tab == "jurnal_perkuliahan" and kuliah_id:
                    content_html = self._render_jurnal_meeting(href, html, kuliah_id, session=session)
                else:
                    # tab content is a lazy child component: run its __lazyLoad commit
                    children = self._hydrate_lazy(href, html, session=session)
                    content_html = "\n".join(children.values()) if children else html
                content_html = re.sub(r"<script.*?</script>", "", content_html, flags=re.S)
                if tab == "rps_bahan_ajar":
                    entry["sections"] = _parse_rps_sections(content_html)
                    entry["belum_rps"] = "belum memiliki rps" in _strip_tags(content_html).lower()
                elif tab == "jurnal_perkuliahan":
                    entry.update(_parse_jurnal_meta(content_html))
                    if kuliah_id:
                        entry["kuliah_id"] = kuliah_id
                    entry["rows"] = _parse_jurnal(content_html)
                else:
                    tables = _split_peserta_nim(_parse_tables(content_html))
                    entry["rows"] = [row for t in tables for row in t]
            except Exception as e:  # per-tab: shape stays stable, never sink the page
                entry["error"] = str(e)
                entry["error_type"] = type(e).__name__
            tabs[tab] = entry
        # ponytail: all requested tabs failed -> raise so @api_response doesn't report fake 200
        if tabs and all(t["error"] for t in tabs.values()):
            raise SiakangUpstreamError(
                "All detail tabs failed: " + "; ".join(f"{k}: {v['error']}" for k, v in tabs.items()))
        return {"url": href, "header": header, "tabs": tabs}

    def _render_jurnal_meeting(self, href: str, jurnal_html: str, kuliah_id: str,
                               session=None) -> str:
        """Re-render the Jurnal tab for one meeting (mount lazy, then set kuliah_id)."""
        comps = [
            (m.start(), unescape(m.group(2)))
            for m in re.finditer(r'wire:snapshot=(["\'])(.*?)\1', jurnal_html, re.S)
        ]
        markers = list(self._lazy_load_markers(jurnal_html).items())
        for lpos, b64 in markers:
            owner_sn = None
            for pos, sn in comps:
                if pos < lpos:
                    owner_sn = sn
                else:
                    break
            if not owner_sn:
                continue
            _, snaps = self._wire_commit(href, owner_sn,
                                         calls=[{"method": "__lazyLoad", "params": [b64]}],
                                         session=session, return_snapshots=True)
            if "pengajaran.jurnal-perkuliahan" in snaps:
                html, _ = self._wire_commit(href, snaps["pengajaran.jurnal-perkuliahan"],
                                            updates={"kuliah_id": kuliah_id},
                                            session=session, return_snapshots=True)
                return html
        return jurnal_html

    # -- biodata ---------------------------------------------------------------

    def get_biodata(self, tab_keys: list[str] | None = None) -> dict:
        """Student biodata tabs from /biodata-mahasiswa (default all BIODATA_TABS)."""
        if tab_keys is not None:
            unknown = [t for t in tab_keys if t not in BIODATA_TABS]
            if unknown:
                raise SiakangError(f"Unknown biodata tab(s): {unknown}. Valid: {BIODATA_TABS}")
        out = {}
        for tab in (BIODATA_TABS if tab_keys is None else tab_keys):
            entry = _empty_biodata_tab(tab)
            try:
                href = f"{BASE}/biodata-mahasiswa?tab={tab}"
                raw = self._get_page(href, f"{BASE}/dashboard/dashboard-akademik")
                raw = re.sub(r"<script.*?</script>", "", raw, flags=re.S)
                # rencana_studi/mbkm render server-side; the other tabs are lazy
                frag = "\n".join(self._hydrate_lazy(href, raw).values()) or raw
                if tab == "biodata":
                    entry.update(_parse_biodata_profile(frag))
                elif tab in ("rwyt_akademik", "kurikulum"):
                    entry["semesters"] = _parse_biodata_cards(frag)
                else:
                    entry["rows"] = _table_rows(frag)
            except Exception as e:  # per-tab: shape stays stable, never sink the page
                entry["error"] = str(e)
                entry["error_type"] = type(e).__name__
            out[tab] = entry
        # ponytail: all requested tabs failed -> raise so @api_response doesn't report fake 200
        if out and all(e["error"] for e in out.values()):
            raise SiakangUpstreamError(
                "All biodata tabs failed: " + "; ".join(f"{k}: {v['error']}" for k, v in out.items()))
        return out

    # -- parsing ---------------------------------------------------------------

    @staticmethod
    def _parse_cards(html) -> list[dict]:
        courses = []
        for card in html.css("div.card"):
            h5s = card.css("h5")
            links = card.css('a[href*="/detail/"]')
            if not h5s:
                continue
            bodies = card.css(".card-body")
            body = bodies[0] if bodies else card

            spans = [_clean(s) for s in body.css(".small span")]
            badges = body.css(".badge")

            schedules, lecturers = [], []
            for h6 in body.css("h6"):
                label = _clean(h6).upper()
                section = None
                for anc in h6.iterancestors():
                    lis = anc.css(".list-unstyled li")
                    if lis:
                        section = lis
                        break
                if not section:
                    continue
                if label.startswith("JADWAL"):
                    for li in section:
                        spans_li = [_clean(s) for s in li.css("span")]
                        entry = {"day": None, "time": None, "room": None}
                        for sp in spans_li:
                            m = TIME_RE.search(sp)
                            words = sp.split()
                            if m and words:
                                # keep the day name exactly as Siakang provides it (Indonesian)
                                entry["day"] = words[0]
                                entry["time"] = m.group()
                            elif sp.lower().startswith("ruang"):
                                entry["room"] = sp
                        schedules.append(entry)
                elif label == "DOSEN PENGAMPU":
                    lecturers = [_clean(li) for li in section]

            credits_text = badges[0].get_all_text().split() if badges else []
            courses.append({
                "name": _clean(h5s[0]),
                "code": spans[0] or None if len(spans) > 0 else None,
                "schedule_code": spans[1] or None if len(spans) > 1 else None,
                "mode": spans[2].title() if len(spans) > 2 and spans[2] else None,
                "credits": int(credits_text[0]) if credits_text and credits_text[0].isdigit() else None,
                "schedules": schedules,
                "lecturers": lecturers,
                "schedule_id": links[0].attrib["href"].rsplit("/", 1)[-1] if links else None,
            })
        return courses
