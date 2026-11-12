"""Download Charlotte's public 311 service requests to local Parquet files.

The city publishes the data through an ArcGIS map service that returns at most
7,500 rows per request. This script pages through it by OBJECTID, pausing
between requests so it stays a polite guest on a public server.

It can be stopped and rerun: it picks up after the last page it saved.

    uv run python -m clt311.download            # download or resume
    uv run python -m clt311.download --fresh    # start over
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

SERVICE = "https://gis.charlottenc.gov/arcgis/rest/services/ODP/ServiceRequests311/MapServer/0"
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "_manifest.json"

PAGE_SIZE = 7500
PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 180
RETRY_WAITS = (5, 15, 30, 60, 120, 240)
# A generic client name only: no personal details go to the city's server.
USER_AGENT = "clt311-data-download/0.1 (python-urllib)"

# ArcGIS field types -> Parquet column types. Dates arrive as milliseconds
# since 1970 and are stored as they come; conversion happens in the SQL step.
FIELD_TYPES = {
    "esriFieldTypeOID": pa.int64(),
    "esriFieldTypeInteger": pa.int64(),
    "esriFieldTypeSmallInteger": pa.int64(),
    "esriFieldTypeDouble": pa.float64(),
    "esriFieldTypeSingle": pa.float64(),
    "esriFieldTypeString": pa.string(),
    "esriFieldTypeDate": pa.int64(),
    "esriFieldTypeGlobalID": pa.string(),
    "esriFieldTypeGUID": pa.string(),
}


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def log(message: str) -> None:
    stamp = dt.datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def get_json(url: str, params: dict[str, str]) -> dict:
    """GET a JSON document, retrying with growing waits on errors."""
    full = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(full, headers={"User-Agent": USER_AGENT})
    last_problem = ""
    for attempt, wait in enumerate((0, *RETRY_WAITS)):
        if wait:
            log(f"  retry {attempt} of {len(RETRY_WAITS)} in {wait}s ({last_problem})")
            time.sleep(wait)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as exc:
            last_problem = f"{type(exc).__name__}: {exc}"
            continue
        if "error" in body:
            last_problem = f"server error: {body['error']}"
            continue
        return body
    raise RuntimeError(f"Gave up after {len(RETRY_WAITS)} retries. Last problem: {last_problem}")


def layer_info() -> dict:
    return get_json(SERVICE, {"f": "json"})


def server_count() -> int:
    return int(get_json(f"{SERVICE}/query", {"where": "1=1", "returnCountOnly": "true", "f": "json"})["count"])


def build_schema(fields: list[dict]) -> pa.Schema:
    columns = []
    for field in fields:
        arrow_type = FIELD_TYPES.get(field["type"])
        if arrow_type is None:  # geometry and other types we do not need
            continue
        columns.append(pa.field(field["name"], arrow_type))
    return pa.schema(columns)


def saved_pages() -> list[Path]:
    return sorted(RAW.glob("page_*.parquet"))


def last_saved_objectid() -> int:
    pages = saved_pages()
    if not pages:
        return 0
    # File names are page_<first>_<last>.parquet
    return int(pages[-1].stem.split("_")[2])


def rows_already_saved() -> int:
    return sum(pq.ParquetFile(p).metadata.num_rows for p in saved_pages())


def save_page(features: list[dict], schema: pa.Schema) -> Path:
    rows = [feature["attributes"] for feature in features]
    columns = {name: [row.get(name) for row in rows] for name in schema.names}
    table = pa.table(columns, schema=schema)
    first = rows[0]["OBJECTID"]
    last = rows[-1]["OBJECTID"]
    target = RAW / f"page_{first:09d}_{last:09d}.parquet"
    temp = target.with_suffix(".tmp")
    pq.write_table(table, temp, compression="zstd")
    os.replace(temp, target)
    return target


def write_manifest(manifest: dict) -> None:
    temp = MANIFEST.with_suffix(".tmp")
    temp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(temp, MANIFEST)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fresh", action="store_true", help="delete earlier pages and start over")
    args = parser.parse_args()

    if args.fresh and RAW.exists():
        shutil.rmtree(RAW)
    RAW.mkdir(parents=True, exist_ok=True)

    info = layer_info()
    schema = build_schema(info["fields"])
    count_at_start = server_count()
    resume_after = last_saved_objectid()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() and resume_after else {}
    manifest.setdefault("source", SERVICE)
    manifest.setdefault("started_at", now_utc())
    manifest.setdefault("server_count_at_start", count_at_start)
    manifest.setdefault("server_last_edit_at_start", info.get("editingInfo", {}).get("lastEditDate"))
    manifest.setdefault("columns", schema.names)
    manifest["runs"] = manifest.get("runs", []) + [{"started_at": now_utc(), "resumed_after_objectid": resume_after}]
    write_manifest(manifest)

    total = rows_already_saved()
    log(f"Server holds {count_at_start:,} rows. Already saved: {total:,}. Starting after OBJECTID {resume_after:,}.")

    page_number = len(saved_pages())
    after = resume_after
    while True:
        body = get_json(
            f"{SERVICE}/query",
            {
                "where": f"OBJECTID > {after}",
                "outFields": "*",
                "orderByFields": "OBJECTID ASC",
                "resultRecordCount": str(PAGE_SIZE),
                "returnGeometry": "false",
                "f": "json",
            },
        )
        features = body.get("features", [])
        if not features:
            break
        path = save_page(features, schema)
        page_number += 1
        total += len(features)
        after = features[-1]["attributes"]["OBJECTID"]
        share = total / count_at_start if count_at_start else 0
        log(f"page {page_number}: {len(features):,} rows, up to OBJECTID {after:,}. {total:,} saved ({share:.0%}). {path.name}")
        time.sleep(PAUSE_SECONDS)

    count_at_end = server_count()
    end_info = layer_info()
    manifest.update(
        {
            "finished_at": now_utc(),
            "server_count_at_end": count_at_end,
            "server_last_edit_at_end": end_info.get("editingInfo", {}).get("lastEditDate"),
            "rows_saved": total,
            "pages_saved": len(saved_pages()),
        }
    )
    write_manifest(manifest)

    log(f"Done. Saved {total:,} rows in {len(saved_pages())} pages.")
    log(f"Server count at start {count_at_start:,}, at end {count_at_end:,}.")
    if total == count_at_end:
        log("Row count matches the server.")
        return 0
    log(f"MISMATCH: saved {total:,} but the server now reports {count_at_end:,} (difference {count_at_end - total:+,}).")
    return 2


if __name__ == "__main__":
    sys.exit(main())
