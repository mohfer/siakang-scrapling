# API Reference

Everything in this library revolves around one class: **`SiakangClient`**.
You create it with your Siakang login credentials, use it inside a `with`
block, and call its methods to fetch data.

```python
from siakang import SiakangClient

with SiakangClient(email="xxx@student.untirta.ac.id", password="...") as client:
    schedule = client.get_schedule()
```

The `with` block handles logging in and out for you. Every method below must be
called on a client opened this way — otherwise you get the error
*"Client is not open"*.

## Constructor Options

```python
SiakangClient(email, password, session_file=None)
```

| Parameter | Type | Default | Description |
|---|---|---|---|
| `session_file` | `str \| Path \| bool \| None` | `None` | Persists login cookies so later runs skip the login round-trip. `True` uses a per-account file derived from the email hash (each account gets its own file); a path string uses that exact file. Expired sessions automatically fall back to a full login. |

```python
from siakang import SiakangClient

client = SiakangClient(email, password,
                       session_file=True)       # skip re-login between runs
```

::: warning session_file holds live credentials
The session file contains valid login cookies — treat it like a password.
Its location follows the current working directory unless you pass an explicit
path, and it should never be committed to version control.
:::

---

## Quick Overview

| Method | What it returns | Source page |
|---|---|---|
| [`list_semesters()`](#list_semesters) | All semesters you can switch to | `/dashboard/list-semester` |
| [`get_schedule()`](#get_schedule) | Your weekly class schedule | `/jadwal_perkuliahan` |
| [`get_grades()`](#get_grades) | Study results: scores, letters, IP & IPK | `/hasil-studi` |
| [`get_detail()`](#get_detail) | Everything about one course offering | `/jadwal_perkuliahan/detail/<id>` |
| [`get_biodata()`](#get_biodata) | Your profile & history tabs (biodata, riwayat, kurikulum, MBKM, ...) | `/biodata-mahasiswa?tab=...` |

All of them return **plain Python dictionaries** — no custom objects — so you
can freely serialize them to JSON.

---

## list_semesters

Lists every semester available on your account, newest first. Useful to
discover which semester codes exist before calling other methods.

```python
semesters = client.list_semesters()
```

**Parameters:** none.

**Returns** a list of dicts:

```python
[{
    "code": "20261",                    # str | None — use this in get_schedule(semester=...)
    "name": "2026/2027 Gasal",
    "id": "019c0c58-a01f-...",          # internal UUID — str | None
    "active": True,                     # True = currently selected on your account
}, ...]
```

::: tip When would I use this?
When you don't know the semester code, or you want to show a semester picker
in your own app.
:::

## get_schedule

Fetches your **weekly class schedule** — the same cards you see under
*Perkuliahan → Jadwal Perkuliahan* in List View.

```python
rows = client.get_schedule()                      # active semester
rows = client.get_schedule(semester="20252")      # specific semester
```

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `semester` | `str \| None` | `None` | Semester code from `list_semesters()` (`"code"` field). `None` keeps whatever semester is currently selected in this session. |
| `detail` | `bool` | `False` | When `True`, every row also carries a `detail` object (see [get_detail](#get_detail)). Fetches all detail pages in parallel (up to [`PARALLEL_DETAIL_WORKERS`](#constants)) — measured ~2.9x faster than sequential. A failed course yields `detail={"url": None, "header": {}, "tabs": {}, "error": ..., "error_type": ...}` instead of raising; if *every* course fails, raises `SiakangUpstreamError`. |

**Returns** a list of dicts, one per course:

```python
[{
    "name": "Mata Kuliah Satu",       # course name
    "code": "INF600001",              # course code — str | None when absent
    "schedule_code": "2600000001",    # schedule/offering code — str | None when absent
    "mode": "Offline",                # Offline / Online / Hybrid — str | None when absent
    "credits": 2,                     # SKS — int | None
    "schedules": [                    # one entry per weekly session
         {"day": "Senin", "time": "07:30 - 09:10",
          "room": "Ruang Kuliah Contoh 101"},
    ],
    "lecturers": ["Dosen Contoh"],   # teaching team
    "schedule_id": "019bde9b-...",    # offering UUID — key for get_detail
}]
```

An empty schedule returns `[]` (no raise). Raises `SiakangNotFoundError` if the given `semester` code doesn't exist.

## get_grades

Fetches your **study results** from *Rencana Studi → Hasil Studi*: per-course
scores plus the semester GPA (**IP**) and cumulative GPA (**IPK**).

```python
result = client.get_grades()                  # current session's semester
result = client.get_grades(semester="20251")  # specific semester
```

**Parameters:** same `semester` behaviour as [get_schedule](#get_schedule).

**Returns:**

```python
{
    "ip": 3.50,     # float | None — None until grades are published
    "ipk": 3.40,    # float | None
    "courses": [{
        "no": 1,
        "schedule_code": "2600000001",
        "name": "Mata Kuliah Satu",
        "code": "INF600001",
        "credits": 2,                  # int | None
        "lecturers": ["Dosen Satu, S.T., M.T."],
        "score": 85.0,     # Nilai — None until published
        "letter": "B+",    # Mutu — None until published
    }, ...]
}
```

::: warning Grades not published yet?
If a lecturer hasn't released the grades, `score`, `letter`, `ip` and `ipk`
come back as `None`. That is normal — check again later.
:::

## get_detail

Opens the **detail page of one course offering** and collects everything on it:
the header card (Kode Jadwal, Kelas, Dosen, Ruang dan Waktu, Pertemuan
Terlaksana) plus all four tabs — RPS & Bahan Ajar, Peserta (participants),
Jurnal Perkuliahan and Rekap Jurnal Perkuliahan.

```python
detail = client.get_detail("019bde9b-a01f-...")       # a schedule_id
detail = client.get_detail(sid, tab_keys=["peserta"]) # header + peserta only
detail = client.get_detail(sid, tab_keys=["jurnal_perkuliahan"],
                           kuliah_id="019bde9b-...")   # a specific meeting
```

Where do I get a `schedule_id`? From any row of
[`get_schedule()`](#get_schedule) — it's the `"schedule_id"` field.

`tab_keys` picks which tabs to fetch. The header card is always fetched,
regardless of `tab_keys`.

- `None` (default) → **all four tabs**.
- `["peserta"]` (or any list of keys) → only those tabs.
- `[]` (empty list) → **no tabs at all** — the result has an empty
  `tabs` `{}` and only a `header`. To explicitly skip tabs, pass `[]`.

Unknown keys raise `SiakangError` (with the valid keys listed).

Valid keys are listed below in [Constants](#constants) (`TABS`).

> **Note:** the library's default (`None` = all tabs) is *not* the same as the
> CLI. The `scrape_detail.py` tool defaults to **`peserta` only** (see
> [CLI Examples](./cli)), because it is meant for a quick look. Call
> `client.get_detail(id, tab_keys=TABS)` if you want every tab from Python.

`kuliah_id` re-selects the meeting on the Jurnal tab. Get ids from the tab's
own `pertemuan` list (first fetch without `kuliah_id`, then pick an id).

**Returns:**

```python
{
    "url": "https://siakang.untirta.ac.id/jadwal_perkuliahan/detail/<id>",
    "header": {
        "kode_jadwal": "2600000001",
        "mata_kuliah": "Mata Kuliah Satu",
        "kelas": "A24",
        "dosen": "Dosen Dummy, S.T., M.T.I",
        "ruang_dan_waktu": "Ruang Kuliah Contoh 101, Senin 09:10 - 10:50",
        "pertemuan_terlaksana": "0 Kali",
    },
    "tabs": {
        "rps_bahan_ajar":            { "sections": {...}, "belum_rps": False, "error": None, "error_type": None },
        "peserta":                   { "rows": [...], "error": None, "error_type": None },
        "jurnal_perkuliahan":        { "rows": [...], "pertemuan": [...], "kuliah_id": None, "topik": "...", "rps_materi": "...", "error": None, "error_type": None },
        "rekap_jurnal_perkuliahan":  { "rows": [...], "error": None, "error_type": None },
    }
}
```

Each tab contains:

- `rows` — flat list of record dicts; every HTML table in the tab is merged
  into one list. Each dict maps a table column name → cell value (all `str`).
  Column names are lowercased and spaces become underscores, so the header
  *"Wali Setuju"* becomes the key `wali_setuju`, e.g.
  `[{"no": "1", "nama": "MAHASISWA CONTOH", "nim": "3337000001", "wali_setuju": "Ya", ...}]`.
  If a name cell ends with the student's NIM, it is split into its own `nim` key.
- `error` / `error_type` — `None` on success. On failure `error` holds the
  message and `error_type` the exception class name; the tab's data keys stay
  present (empty), so the shape never changes.
- If **every** requested tab fails, the call raises `SiakangUpstreamError`
  instead of returning empty tabs.

### RPS & Bahan Ajar (`rps_bahan_ajar`)

This tab is a page with named sections instead of a single table, so it uses
a `sections` map keyed by the section's `<h4>` heading (the heading turned
into a lowercased key with underscores, e.g. *"Bahan Ajar"* → `bahan_ajar`).
Only headings actually present on the page appear — a course without RPS has
just `daftar_rps`. Tables inside become records; non-table content (download
link cards) becomes `{"judul": ..., "url": ...}` rows.

The tab entry also carries `belum_rps` (`true` when the schedule has no RPS
yet — the site shows a "Jadwal ini belum memiliki RPS" alert and an empty
`daftar_rps` section):

```python
{
    "sections": {
        "bahan_ajar":    [ {"judul": "Konsep Resiko", "url": ""} ],
        "rps_materi":    [ {"no": "1", "cpmk": "...", "materi": "...", "metode_penyampaian": "...", "alokasi_waktu": "..."} ],
        "evaluasi_aspek":[ {"no": "1", "aspek_evaluasi": "Aktivitas Partisipatif", "rencana_evaluasi": "...", "bobot": "50"} ],
        "rps_referensi": [ {"no": "1", "referensi": "G. Stoneburner, ..."} ],
    },
    "belum_rps": False,
    "error": None,
    "error_type": None,
}
```

### Jurnal Perkuliahan (`jurnal_perkuliahan`)

Attendance here is a radio group (Hadir / Izin / Sakit / Tanpa Alasan); the
selected option is reported. An unchecked radio or empty keterangan comes
back as `None` (the site's literal `-` cell text is kept as-is). The tab also
carries the meeting picker, the lecture topic and the RPS Materi selection
(both set by the lecturer, `None` until then).

```python
{
    "pertemuan": [                       # meeting picker options
        {"id": "", "label": "-- Pilih Pertemuan"},
        {"id": "019bde9b-...", "label": "Senin, PK. 09:10 - 10:50 || Ruang ..."},
    ],
    "kuliah_id": None,                   # selected meeting ('' when picker exists with default selected)
    "topik": None,                       # lecture topic text — None until set
    "rps_materi": None,                  # selected RPS Materi label — None until set
    "rows": [{
        "no": 1,                         # int | None
        "nama": "MAHASISWA CONTOH",
        "nim": "3337000001",             # str | None
        "status_registrasi": "Aktif",
        "status_kehadiran": "Tanpa Alasan",   # one of Hadir / Izin / Sakit / Tanpa Alasan, or None
        "keterangan": None,
    }],
    "error": None,
    "error_type": None,
}
```

Pass `kuliah_id=<id from pertemuan>` to `get_detail` to re-render the
attendance table for that meeting.

::: tip detail=True shortcut
Instead of looping manually, call
`client.get_schedule(detail=True)` once — every schedule row then already
contains its own `detail` object. If one course's detail fetch fails, that
row's `detail` is `{"url": None, "header": {}, "tabs": {}, "error": ...,
"error_type": ...}`; if *every* course fails it raises
`SiakangUpstreamError`. A single-course schedule that fails returns the
error-shaped `detail` without raising.
:::

## get_biodata

Fetches your **student profile page** (*Profil Mahasiswa*) tab by tab:
biodata, riwayat akademik, riwayat registrasi, kurikulum, rencana studi and
MBKM. Every tab is a separate Livewire component behind
`/biodata-mahasiswa?tab=<key>`.

```python
data = client.get_biodata()                                # all six tabs
data = client.get_biodata(tab_keys=["biodata", "mbkm"])    # selected tabs only
```

**Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `tab_keys` | `list[str] \| None` | `None` | `None` = all tabs in [`BIODATA_TABS`](#constants); `[]` = no tabs. Unknown keys raise `SiakangError`. |

**Returns** one entry per fetched tab, each with an `error` field like
[get_detail](#get_detail) tabs (`None` on success):

```python
{
    "biodata": {
        "nama": "MAHASISWA CONTOH",
        "nim": "3337000001",
        "status": "Aktif",
        "prodi": "INFORMATIKA",
        "angkatan": "2024",
        "dosen_wali": "Dosen Wali Contoh, S.Kom., M.T.I",
        "contact": {                       # labeled contact fields
            "nim": "3337000001",
            "nik": "3300000000000001",
            "email": "mahasiswa.contoh@student.untirta.ac.id",
            "agama": "Islam",
            "status_kawin": "-",
            "jenis_kelamin": "Laki-laki",
            "ttl": "Serang, 1 Januari 2006",
            "alamat": "Jl. Contoh No. 1 (Kota Serang)",
            "no_hp": "0812 (Kota Serang)",
        },
        "error": None,
        "error_type": None,
    },
    "rwyt_akademik": {                     # one card per semester
        "semesters": [{
            "semester": "20251",            # semester code
            "total_sks": 20,                # int | None
            "ips": 3.58,                    # float | None
            "rows": [{"no": "1", "kode_mk": "INF600001", "nama_mk": "Mata Kuliah Satu",
                      "sks": "2", "nilai_angka": "85", "nilai_huruf": "B+"}],
        }],
        "error": None,
        "error_type": None,
    },
    "rwyt_registrasi": {
        "rows": [{"semester": "20251", "semester_ke": "1", "jumlah": "Rp1.000.000",
                  "tanggal_bayar": "-", "metode_pembayaran": "VA1", "status": "Lunas"}],
        "error": None,
        "error_type": None,
    },
    "kurikulum": {                         # one card per curriculum semester
        "semesters": [{
            "semester": "1",                # curriculum ordinal (1..8)
            "total_sks": None,              # only when the card carries a "Total SKS:" summary
            "ips": None,
            "rows": [{"no": "1", "kode_mk": "UNI600101",
                      "nama_mk": "Pendidikan Agama Sudah ditempuh",
                      "jenis": "Wajib", "sks": "2", "wajib": "Ya"}],
        }],
        "error": None,
        "error_type": None,
    },
    "rencana_studi": {
        "rows": [{"no": "1.", "nama_kelas": "#2600000001", "kode_mk": "INF600001",
                  "nama_mk": "Mata Kuliah Satu", "sks": "2 SKS",
                  "kode_jadwal": "2600000001",
                  "jadwal_kuliah": "Senin 09.10 - 10.50 WIB (Ruang Contoh)",
                  "status": "Disetujui"}],
        "error": None,
        "error_type": None,
    },
    "mbkm": {
        "rows": [{"no": "1", "kode_mk": "INF600099", "nama_mk": "Mata Kuliah MBKM",
                  "sks": "3", "kode_jadwal": "2600000099",
                  "dosen_pengampu": "Dosen MBKM", "status": "Aktif"}],
        "error": None,
        "error_type": None,
    },
}
```

Notes:

- Table cell values are strings, same convention as the other methods;
  structured fields are typed (`ips` → `float | None`, `total_sks` →
  `int | None`). Missing structured scalars are `None`; keys are always
  present (`total_sks`/`ips` included, `None` when the card has no such
  summary line).
- `detail`-style generic key names come from the site's own headings, so
  treat table/header key sets as best-effort.
- If you have no MBKM courses the `mbkm` tab shows the site's
  *"Data tidak tersedia."* placeholder, which is dropped — `rows` is `[]`.
- A tab that fails to render reports `error`/`error_type` and keeps its
  (empty) data keys; the rest still returns. If **every** requested tab
  fails, the call raises `SiakangUpstreamError`.

## Constants

| Name | Value | Meaning |
|---|---|---|
| `BASE` | `"https://siakang.untirta.ac.id"` | Root URL every request is built from. |
| `TABS` | `["rps_bahan_ajar", "peserta", "jurnal_perkuliahan", "rekap_jurnal_perkuliahan"]` | Detail-page tab keys accepted by `get_detail(tab_keys=...)`. The four tabs in order. |
| `BIODATA_TABS` | `["biodata", "rwyt_akademik", "rwyt_registrasi", "kurikulum", "rencana_studi", "mbkm"]` | Biodata-page tab keys accepted by `get_biodata(tab_keys=...)`. |
| `PARALLEL_DETAIL_WORKERS` | `4` | Max parallel fetches inside `get_schedule(detail=True)`. Kept low on purpose — more (e.g. 8) is faster but trips Siakang's WAF (HTTP 520 / temporary block). |

## Errors

Every failure raises a subclass of `SiakangError`:

| Exception | Meaning |
|---|---|
| `SiakangError` | Client misuse / validation: client not open, unknown `tab_keys` |
| `SiakangAuthError` | Wrong email/password, or the session expired mid-run |
| `SiakangNotFoundError` | The requested semester doesn't exist |
| `SiakangUpstreamError` | Siakang server misbehaved or changed; usually retry later |

See [Errors & Responses](./errors-and-responses) for turning these into clean
API responses automatically.
