"""Shared fixtures: HTML builders and a fake HTTP session (no real network)."""

import base64
import html
import json
from urllib.parse import urlparse

import pytest
from scrapling.parser import Selector

from siakang.client import BASE

CSRF = "test-csrf-token"


# ---------------------------------------------------------------- responses


class FakeResponse:
    """Minimal stand-in for scrapling's Response."""

    def __init__(self, body="", status=200, url=f"{BASE}/x", content_type="html"):
        self.status = status
        self.url = url
        if content_type == "json":
            self.body = body.encode() if isinstance(body, str) else body
            self.html_content = body if isinstance(body, str) else body.decode()
        else:
            self.html_content = body
            self.body = body.encode()

    @property
    def text(self):
        return self.html_content

    def css(self, selector):
        return Selector(self.html_content).css(selector)


class FakeCurlCookies:
    def __init__(self):
        self._d = {"siakang_session": "abc123"}

    def set(self, name, value):
        self._d[name] = value

    def get_dict(self):
        return dict(self._d)


class FakeCurlSession:
    def __init__(self):
        self.cookies = FakeCurlCookies()


class FakeSession:
    """Route requests through (method, url_predicate, handler) tuples."""

    closed = False
    _curl_session = FakeCurlCookies()

    def __init__(self, handlers):
        self.handlers = handlers
        self.calls = []
        self._curl_session = FakeCurlSession()

    def get(self, url, headers=None, **kw):
        self.calls.append(("GET", url))
        kwargs = {"headers": headers, **kw}
        for method, pred, handler in self.handlers:
            if method == "GET" and pred(url):
                return handler(url, kwargs)
        raise AssertionError(f"unrouted GET {url}")

    def post(self, url, headers=None, **kw):
        self.calls.append(("POST", url))
        kwargs = {"headers": headers, **kw}
        for method, pred, handler in self.handlers:
            if method == "POST" and pred(url):
                return handler(url, kwargs)
        raise AssertionError(f"unrouted POST {url}")

    def close(self):
        self.closed = True

    def __exit__(self, *exc):
        self.closed = True
        return False


class FakeFetcherSession:
    """Replaces scrapling's FetcherSession context manager in tests."""

    closed = False

    def __init__(self, inner):
        self.inner = inner

    def __enter__(self):
        return self.inner

    def __exit__(self, *exc):
        self.closed = True
        return False


# ---------------------------------------------------------------- html builders


def login_html(csrf=CSRF, with_token=True):
    token = '<input type="hidden" name="_token" value="LOGIN_TOKEN">' if with_token else ""
    return f'<html data-csrf="{csrf}"><title>Login - Siakang</title><body><form>{token}</form></body></html>'


def dashboard_html(csrf=CSRF):
    return f'<html data-csrf="{csrf}"><title>Dashboard - Siakang</title><body>ok</body></html>'


def semester_card(code, name, uuid, active=False):
    icon = '<i class="bi bi-check2-circle"></i>' if active else ""
    return (
        f'<div class="card-body"><h5 class="card-title">{icon} {name}</h5>'
        f'<p class="card-text">Kode Semester #{code}</p>'
        f'<a href="{BASE}/dashboard/change-semester/{uuid}" class="btn">Aktifkan</a></div>'
    )


def list_semesters_page(cards, next_page=None):
    page_links = ""
    if next_page:
        page_links = f'<a href="{BASE}/dashboard/list-semester?page={next_page}">2</a>'
    pagination = f'<div class="pagination">{page_links}</div>' if page_links else ""
    cards_html = "".join(f'<div class="card">{c}</div>' for c in cards)
    return f"<html data-csrf='{CSRF}'>{cards_html}<div class='pagination'>{page_links}</div></html>"


def schedule_card(name, code, sched_code, mode, sks, day, time_, room, lecturers, schedule_id):
    lis_schedule = (
        f'<li><div><span><i></i>{day} {time_} WIB</span>'
        f'<span><i></i>{room}</span></div></li>'
    )
    lis_dosen = "".join(f'<li><i></i>{l}</li>' for l in lecturers)
    return f"""
<div class="card border shadow-sm rounded-1">
 <div class="card-body p-3 d-flex flex-column gap-2">
  <div class="d-flex flex-wrap justify-content-between align-items-start gap-2">
   <div>
    <h5 class="fw-semibold text-dark mb-1">{name}</h5>
    <div class="small d-flex flex-wrap gap-2 align-items-center">
     <span><i></i>{code}</span>
     <span><i></i>{sched_code}</span>
     <span class="text-uppercase"><i></i>{mode}</span>
    </div>
   </div>
   <span class="badge">{sks} SKS</span>
  </div>
  <div class="border-top pt-2 mt-2"><h6>Jadwal Kuliah Reguler</h6>
   <ul class="list-unstyled">{lis_schedule}</ul></div>
  <div class="border-top pt-2 mt-2"><h6>Dosen Pengampu</h6>
   <ul class="list-unstyled">{lis_dosen}</ul></div>
  <a href="{BASE}/jadwal_perkuliahan/detail/{schedule_id}" class="btn">Detail</a>
 </div>
</div>"""


def snapshot_attr(name, comp_id="id1", data=None):
    snap = json.dumps({"data": data or {}, "memo": {
        "id": comp_id, "name": name, "path": "p", "method": "GET",
        "children": [], "scripts": [], "assets": [], "errors": [], "locale": "id"}})
    return html.escape(snap, quote=True)


def jadwal_page():
    """Schedule page carrying the two components the client expects."""
    toggle = json.dumps({"data": {}, "memo": {"id": "t1", "name": "jadwal.toggle-jadwal",
                                              "path": "", "method": "GET", "children": []}})
    main = json.dumps({"data": {}, "memo": {"id": "m1", "name": "mahasiswa.jadwal-mahasiswa",
                                            "path": "", "method": "GET", "children": []}})
    # single-quote variant on purpose: exercises the alternate delimiter path
    return (f"<html data-csrf=\"{CSRF}\">"
            f"<div wire:snapshot='{toggle}' wire:id='t'></div>"
            f"<div wire:snapshot='{main}' wire:id='m'></div>"
            "<button>list view</button></html>")


def lw_response(rendered: dict):
    """Build a livewire/update JSON response echoing rendered html per component."""
    comps = []
    for name, body in rendered.items():
        snap = json.dumps({"data": {}, "memo": {"id": "x", "name": name,
                                                "path": "", "method": "GET", "children": []}})
        comps.append({"snapshot": snap, "effects": {"html": body}})
    return json.dumps({"components": comps, "assets": []})


def mount_params(fields: dict) -> str:
    payload = {"data": {"forMount": [[fields], {"s": "arr"}]},
               "memo": {"id": "mp", "name": "__mountParamsContainer"}, "checksum": "c"}
    raw = json.dumps(payload)
    return base64.b64encode(raw.encode()).decode()


def detail_component(name, lazy_b64=None, comp_id="c1"):
    marker = ""
    if lazy_b64:
        marker = f"<span x-intersect=\"$wire.__lazyLoad(&#039;{lazy_b64}&#039;)\"></span>"
    esc = snapshot_attr(name, comp_id)
    return f'<div wire:snapshot="{esc}" wire:id="{comp_id}">{marker}</div>'


def detail_header_html(kelas="A24", dosen="Dosen Dummy, S.T., M.T.I"):
    return (
        '<div><h5 class="mt-0">Kode Jadwal</h5><p>2600000001</p></div>'
        '<div><h5 class="mt-0">Mata Kuliah</h5><p>Mata Kuliah Satu</p></div>'
        f'<div><h5 class="mt-0">Kelas</h5>{kelas}<br></div>'
        f'<div><h5 class="mt-0">Dosen</h5>{dosen}<br></div>'
        '<div><h5 class="mt-0">Ruang dan Waktu</h5><p>Ruang Kuliah Contoh 101, Senin 09:10 - 10:50</p></div>'
    )


PESERTA_TABLE_HTML = """
<div><table><thead><tr>
<th>No</th><th>Nama</th><th>Wali Setuju</th><th>Jumlah Pertemuan</th><th>Hadir</th><th>Tidak Hadir</th>
</tr></thead><tbody>
<tr><td>1</td><td>STUDENT ONE 1111110001</td><td>Ya</td><td>0</td><td>0</td><td>0</td></tr>
<tr><td>2</td><td>STUDENT TWO 2222220002</td><td>Ya</td><td>0</td><td>0</td><td>0</td></tr>
</tbody></table></div>"""


def grades_table_html(published=True):
    nilai = lambda score, letter: (f"<td>{score}</td><td>{letter}</td>" if published
                                   else "<td></td><td></td>")
    rows = "".join(
        f"<tr><td class='text-center'>{i}</td><td>2600000001</td>"
        f"<td>{name} ({code}) {sks} SKS</td><td>1. {lect}</td>{nilai(score, letter)}</tr>"
        for i, (name, code, sks, lect, score, letter) in enumerate([
            ("Mata Kuliah Satu", "INF600001", 2, "1. Dosen Satu", "85.0", "B+"),
            ("Mata Kuliah Dua", "INF600002", 3, "1. Dosen Contoh", "90", "A"),
        ], start=1)
    )
    ip_html = "3.50" if published else ""
    ipk_html = "3.40" if published else ""
    summary = (f'<tr><td colspan="7"><p>IP :<span>{ip_html}</span></p></td></tr>'
               f'<tr><td colspan="7"><p>IPK :<span>{ipk_html}</span></p></td></tr>')
    return (f"<table><thead><tr><th>No.</th><th>Kode Jadwal</th><th>Mata Kuliah</th>"
            f"<th>Dosen</th><th>Nilai</th><th>Mutu</th></tr></thead>"
            f"<tbody>{rows}{summary}</tbody></table>")


def biodata_profile_html():
    rows = "".join(
        f'<div class="d-flex align-items-start mt-3"><i class="bi"></i>'
        f'<div class="w-100"><a class="mt-1"><strong>{label}</strong>'
        f'<span class="text-muted">{value}</span></a></div></div>'
        for label, value in [
            ("NIM", "3337000001"), ("NIK", "3300000000000001"),
            ("Email", "mahasiswa.contoh@student.untirta.ac.id"),
            ("Agama", "Islam"), ("Status Kawin", "-"),
            ("Jenis Kelamin", "Laki-laki"), ("TTL", "Serang, 1 Januari 2006"),
            ("Alamat", "Jl. Contoh No. 1 (Kota Serang)"), ("No HP", "0812 (Kota Serang)"),
        ])
    return (
        '<div class="row"><div class="col-lg-4"><div class="card-body">'
        '<h4 class="mb-0">MAHASISWA CONTOH</h4><p class="text-muted">3337000001</p>'
        '<p class="my-2"><b>Aktif</b></p>'
        '<button class="btn btn-danger">INFORMATIKA</button>'
        '<button class="btn btn-success">2024</button>'
        '<h4 class="font-13 text-uppercase">Dosen Wali :</h4>'
        '<p class="text-muted font-13 mb-3">Dosen Wali Contoh, S.Kom., M.T.I</p>'
        f'</div></div><div class="col-lg-8">{rows}</div></div>'
    )


def riwayat_akademik_html():
    return (
        '<div class="card"><div class="card-body">'
        '<h5>Semester 20251 Hitung IPS</h5>'
        '<p class="text-uppercase fw-bold my-0 font-monospace">Total SKS : 20 SKS</p>'
        '<p class="text-uppercase fw-bold my-0 font-monospace">IPS : 3.58</p>'
        '<table class="table mb-0"><thead><tr><th>No</th><th>Kode MK</th><th>Nama MK</th>'
        '<th>SKS</th><th>Nilai Angka</th><th>Nilai Huruf</th></tr></thead><tbody>'
        '<tr><td>1</td><td>INF600001</td><td>Mata Kuliah Satu</td><td>2</td><td>85</td><td>B+</td></tr>'
        '</tbody></table></div></div>'
    )


def kurikulum_html():
    return (
        '<div class="card"><div class="card-body">'
        '<h5 class="text-uppercase bg-light p-2">Semester 1</h5>'
        '<table class="table mb-0"><thead><tr><th>No</th><th>Kode MK</th><th>Nama MK</th>'
        '<th>Jenis</th><th>SKS</th><th>Wajib</th></tr></thead><tbody>'
        '<tr><td>1</td><th>UNI600101</th><td><h5 class="text-title my-0">Pendidikan Agama</h5>'
        '<span class="badge bg-success">Sudah ditempuh</span></td><td>Wajib</td><td>2</td>'
        '<td><span class="badge bg-success">Ya</span></td></tr>'
        '<tr class="text-start text-md-center"><td colspan="6">Total SKS Terhitung : 20 SKS</td></tr>'
        '</tbody></table></div></div>'
    )


def rencana_studi_html():
    return (
        '<table><thead><tr><th>No</th><th>Nama Kelas</th><th>Kode MK</th><th>Nama MK</th>'
        '<th>SKS</th><th>Kode Jadwal</th><th>Jadwal Kuliah</th><th>Status</th></tr></thead><tbody>'
        '<tr><td>1.</td><td><p>#2600000001</p></td><td><code>INF600001</code></td>'
        '<td>Mata Kuliah Satu</td><td>2 SKS</td><td><code>2600000001</code></td>'
        '<td><p>Senin 09.10 - 10.50 WIB (Ruang Contoh)</p></td>'
        '<td><span>Disetujui</span></td></tr></tbody></table>'
    )


def riwayat_registrasi_html():
    return (
        '<table><thead><tr><th>Semester</th><th>Semester-ke</th><th>Jumlah</th>'
        '<th>Tanggal Bayar</th><th>Metode Pembayaran</th><th>Status</th></tr></thead><tbody>'
        '<tr><td>20251</td><td>1</td><td>Rp1.000.000</td><td>-</td><td>VA1</td><td>Lunas</td></tr>'
        '</tbody></table>'
    )


def mbkm_html(empty=True):
    body = ('<tr><td colspan="7">Data tidak tersedia.</td></tr>' if empty else
            '<tr><td>1</td><td>INF600099</td><td>Mata Kuliah MBKM</td><td>3</td>'
            '<td>2600000099</td><td>Dosen MBKM</td><td>Aktif</td></tr>')
    return (
        '<table><thead><tr><th>No</th><th>Kode MK</th><th>Nama MK</th><th>SKS</th>'
        '<th>Kode Jadwal</th><th>Dosen Pengampu</th><th>Status</th></tr></thead>'
        f'<tbody>{body}</tbody></table>'
    )


# ---------------------------------------------------------------- fixtures


@pytest.fixture
def fake_factory(monkeypatch):
    """Swap FetcherSession for a fake; return a handler-list factory."""
    from siakang.client import FetcherSession as _unused  # noqa: F401 - patch target module
    import siakang.client as cli

    created = {}

    def factory(handlers):
        inner = FakeSession(handlers)
        fetcher = FakeFetcherSession(inner)
        monkeypatch.setattr(cli, "FetcherSession", lambda **kw: fetcher)
        return inner

    created["factory"] = factory
    return factory


def standard_login_handlers(dashboard_url_check=None):
    """Default happy-path login handlers."""
    return [
        ("GET", lambda u: u.endswith("/auth/login"), lambda u, k: FakeResponse(login_html(), url=u)),
        ("POST", lambda u: u.endswith("/auth/login"), lambda u, k: FakeResponse("", status=302)),
        ("GET", lambda u: "dashboard-akademik" in u,
         lambda u, k: FakeResponse(dashboard_html(), url=u)),
    ]
