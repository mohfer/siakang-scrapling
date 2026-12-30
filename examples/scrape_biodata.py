"""CLI: student biodata tabs from /biodata-mahasiswa. Credentials come from .env."""
import argparse
import json
import os
import time

from dotenv import load_dotenv

from siakang import BIODATA_TABS, SiakangClient, api_response


@api_response
def fetch_biodata(email: str, password: str, tabs: list[str] | None):
    with SiakangClient(email, password, session_file=True) as client:
        return client.get_biodata(tab_keys=tabs)


def main():
    parser = argparse.ArgumentParser(description="Scrape student biodata tabs from Siakang")
    parser.add_argument("--tabs", nargs="+", choices=BIODATA_TABS,
                        help="Tab keys to fetch; default = all. Any of: " + ", ".join(BIODATA_TABS))
    parser.add_argument("--json", action="store_true", help="Output full JSON envelope")
    args = parser.parse_args()
    load_dotenv()
    email, password = os.getenv("EMAIL"), os.getenv("PASSWORD")
    if not (email and password):
        raise SystemExit("EMAIL/PASSWORD not set in .env")
    start = time.perf_counter()
    response = fetch_biodata(email, password, args.tabs)
    if args.json:
        print(json.dumps(response.to_dict(), ensure_ascii=False, indent=1))
    elif not response.ok:
        print(f"Error {response.code}: {response.message}")
    else:
        # same shapes as docs/guide/api-reference.md §get_biodata
        data = response.data
        if "biodata" in data:
            bio = data["biodata"]
            if bio["error"]:
                print(f"biodata: error — {bio['error']}")
            else:
                print(f"{bio['nama']} ({bio['nim']}) — {bio['status']}")
                print(f"Prodi: {bio['prodi']} | Angkatan: {bio['angkatan']} | Dosen Wali: {bio['dosen_wali']}")
                for key, value in bio["contact"].items():
                    print(f"{key}: {value}")
        for tab in ("rwyt_akademik", "kurikulum"):
            if tab in data:
                entry = data[tab]
                if entry["error"]:
                    print(f"\n{tab}: error — {entry['error']}")
                else:
                    for sem in entry["semesters"]:
                        print(f"\n{tab} semester {sem['semester']}: {len(sem['rows'])} rows")
        for tab in ("rwyt_registrasi", "rencana_studi", "mbkm"):
            if tab in data:
                entry = data[tab]
                print(f"\n{tab}: {len(entry['rows'])} rows" + (f" (error: {entry['error']})" if entry["error"] else ""))
    print(f"\nElapsed: {time.perf_counter() - start:.2f}s")


if __name__ == "__main__":
    main()
