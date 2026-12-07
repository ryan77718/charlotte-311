"""Build everything from the downloaded pages.

Runs the SQL files in sql/ in order inside one DuckDB database, then writes
the Power BI tables, a local address-level file and the preview page.

    uv run python -m clt311.build
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DATABASE = ROOT / "data" / "clt311.duckdb"
MANIFEST = ROOT / "data" / "raw" / "_manifest.json"
SQL_DIR = ROOT / "sql"
LOCAL_OUTPUT = ROOT / "output" / "local"


def log(message: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {message}", flush=True)


def fiscal_year(day: dt.date) -> int:
    return day.year + (1 if day.month >= 7 else 0)


def pull_date() -> tuple[dt.date, bool]:
    """The day the download finished (Eastern), and whether it did finish."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    finished = manifest.get("finished_at")
    stamp = finished or manifest["started_at"]
    moment = dt.datetime.fromisoformat(stamp)
    # Eastern is UTC-4 or UTC-5; a 5-hour shift gives the right day except in
    # the hour after midnight in summer, which does not matter here.
    return (moment - dt.timedelta(hours=5)).date(), bool(finished)


def connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DATABASE))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--headline-fy", type=int, help="testing only: use this fiscal year as the headline year")
    args = parser.parse_args()

    os.chdir(ROOT)  # the SQL uses paths relative to the project folder
    (ROOT / "powerbi").mkdir(exist_ok=True)
    LOCAL_OUTPUT.mkdir(parents=True, exist_ok=True)

    pulled, finished = pull_date()
    headline_fy = args.headline_fy or fiscal_year(pulled) - 1  # the last complete fiscal year
    if not finished:
        log("NOTE: the download has not finished. Building from the pages saved so far.")

    if DATABASE.exists():
        DATABASE.unlink()
    con = connect()
    con.execute("SET TimeZone = 'UTC'")
    con.execute(f"SET VARIABLE pull_date = DATE '{pulled.isoformat()}'")
    con.execute(f"SET VARIABLE headline_fy = {headline_fy}")
    log(f"Pull date {pulled}. Headline year: fiscal {headline_fy} (July {headline_fy - 1} to June {headline_fy}).")

    for sql_file in sorted(SQL_DIR.glob("*.sql")):
        started = time.perf_counter()
        con.execute(sql_file.read_text(encoding="utf-8"))
        log(f"{sql_file.name} done in {time.perf_counter() - started:.1f}s")

    # Address-level repeat misses: kept on this computer, never shared.
    local_file = LOCAL_OUTPUT / f"repeat_miss_addresses_FY{headline_fy}.csv"
    con.execute(
        f"""
        COPY (
            SELECT address_key AS address, street_block, zip_code, council_district,
                   incidents, reports, services, most_in_any_12_months
            FROM missed_by_address_fy
            WHERE fiscal_year = {headline_fy} AND is_repeat_address
            ORDER BY incidents DESC, reports DESC
        ) TO '{local_file.as_posix()}' (HEADER, DELIMITER ',')
        """
    )
    log(f"Wrote {local_file.relative_to(ROOT)} (address level, stays on this computer)")
    con.close()

    from clt311 import preview

    page = preview.write(DATABASE, headline_fy=headline_fy, pulled=pulled, finished=finished)
    log(f"Wrote {page.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
