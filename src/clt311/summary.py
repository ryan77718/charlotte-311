"""Write a one-page summary of repeat missed pickups for one council district.

    uv run python -m clt311.summary                 # District 1, last full fiscal year
    uv run python -m clt311.summary --district 6

Writes output/District_<d>_repeat_misses_FY<year>.html and, using Microsoft
Edge, a matching PDF sized for US Letter paper. Run the build first.

Shareable: street blocks at most. No house numbers, addresses or free text.
"""

from __future__ import annotations

import argparse
import html
import math
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import duckdb

from clt311.build import DATABASE, ROOT, fiscal_year, pull_date

OUTPUT = ROOT / "output"
EDGE_PATHS = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]
DIRECTIONS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def num(value) -> str:
    return "–" if value is None else f"{value:,}"


def nice_street(text: str | None) -> str:
    """'700 block of MARSH RD' -> '700 block of Marsh Rd'; keeps N/S/E/W and '36th'."""
    if not text:
        return ""
    block, sep, street = text.partition(" block of ")
    if not sep:
        block, street = "", text
    words = []
    for word in street.split(" "):
        if word in DIRECTIONS:
            words.append(word)
        elif word[:1].isdigit():
            words.append(word.lower())
        else:
            words.append("-".join(part.capitalize() for part in word.split("-")))
    return (f"{block} block of " if sep else "") + " ".join(words)


def column_chart(points: list[tuple[int, int]], label_years: set[int]) -> str:
    """A single-series column chart as inline SVG, for print."""
    width, height = 320, 128
    left, right, top, bottom = 30, 6, 14, 20
    plot_w, plot_h = width - left - right, height - top - bottom
    peak = max(v for _, v in points) or 1
    step = 100 if peak > 200 else 50 if peak > 80 else 20
    y_max = math.ceil(peak / step) * step
    slot = plot_w / len(points)
    bar_w = slot * 0.62
    radius = 3

    def y(value: float) -> float:
        return top + plot_h - value / y_max * plot_h

    parts = []
    for tick in range(0, y_max + 1, step):
        ty = y(tick)
        if tick:
            parts.append(f'<line x1="{left}" x2="{width - right}" y1="{ty:.1f}" y2="{ty:.1f}" class="grid"/>')
        parts.append(f'<text x="{left - 5}" y="{ty + 3:.1f}" class="tick" text-anchor="end">{tick}</text>')
    base = y(0)
    for i, (year, value) in enumerate(points):
        x = left + i * slot + (slot - bar_w) / 2
        yt = y(value)
        r = min(radius, (base - yt) / 2, bar_w / 2)
        path = (
            f"M{x:.1f},{base:.1f} L{x:.1f},{yt + r:.1f} Q{x:.1f},{yt:.1f} {x + r:.1f},{yt:.1f} "
            f"L{x + bar_w - r:.1f},{yt:.1f} Q{x + bar_w:.1f},{yt:.1f} {x + bar_w:.1f},{yt + r:.1f} "
            f"L{x + bar_w:.1f},{base:.1f} Z"
        )
        parts.append(f'<path d="{path}" class="bar"><title>Fiscal {year}: {value:,}</title></path>')
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{base + 12:.1f}" class="tick" text-anchor="middle">{str(year)[2:]}</text>'
        )
        if year in label_years:
            parts.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{yt - 4:.1f}" class="value" text-anchor="middle">{value:,}</text>'
            )
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{base:.1f}" y2="{base:.1f}" class="axis"/>')
    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Repeat-miss blocks by fiscal year">'
        + "".join(parts)
        + "</svg>"
    )


def gather(con: duckdb.DuckDBPyConnection, district: str, fy: int) -> dict:
    one = lambda sql, *p: con.execute(sql, list(p)).fetchone()
    q = lambda sql, *p: con.execute(sql, list(p)).fetchall()
    d = {}
    d["reports"], d["incidents"], d["addresses"], d["repeat_addresses"], d["repeat_blocks"], d["blocks"] = one(
        """SELECT reports, incidents, addresses_with_a_miss, repeat_addresses, repeat_blocks, blocks_with_a_miss
           FROM missed_by_district_fy WHERE fiscal_year = ? AND council_district = ?""",
        fy, district,
    )
    d["repeat_block_incidents"], d["block_incidents"] = one(
        """SELECT sum(incidents) FILTER (WHERE is_repeat_block), sum(incidents)
           FROM missed_by_block_fy WHERE fiscal_year = ? AND council_district = ?""",
        fy, district,
    )
    d["city_blocks"] = one("SELECT count(*) FROM missed_by_block_fy WHERE fiscal_year = ?", fy)[0]
    d["top"] = q(
        """SELECT street_block, zip_code, weeks_with_a_miss, incidents, addresses_reporting, services, rank_in_city
           FROM missed_by_block_fy
           WHERE fiscal_year = ? AND council_district = ? AND is_repeat_block
           ORDER BY incidents DESC, weeks_with_a_miss DESC, street_block
           LIMIT 10""",
        fy, district,
    )
    # Blocks tied with the last row shown but left out of the top 10.
    d["tied_out"] = 0
    if len(d["top"]) == 10:
        d["tied_out"] = one(
            """SELECT count(*) FROM missed_by_block_fy
               WHERE fiscal_year = ? AND council_district = ? AND is_repeat_block AND incidents >= ?""",
            fy, district, d["top"][-1][3],
        )[0] - 10
    d["running"] = q(
        """WITH b AS (
               SELECT street_block_key,
                      any_value(street_block) AS street_block,
                      any_value(zip_code) AS zip_code,
                      count(*) FILTER (WHERE is_repeat_block) AS repeat_years,
                      sum(incidents) AS incidents
               FROM missed_by_block_fy
               WHERE fiscal_year BETWEEN ? - 2 AND ? AND council_district = ?
               GROUP BY street_block_key)
           SELECT street_block, zip_code, incidents FROM b
           WHERE repeat_years = 3
           ORDER BY incidents DESC, street_block""",
        fy, fy, district,
    )
    d["by_year"] = q(
        """SELECT fiscal_year, repeat_blocks FROM missed_by_district_fy
           WHERE council_district = ? AND fiscal_year BETWEEN 2017 AND ? ORDER BY 1""",
        district, fy,
    )
    d["services"] = q(
        """SELECT service, count(*) FROM missed_incidents
           WHERE fiscal_year = ? AND council_district = ? GROUP BY 1 ORDER BY 2 DESC""",
        fy, district,
    )
    d["street_wide"] = one(
        """SELECT count(*) FROM (
               SELECT street_block_key, service, received_week, count(*) AS addresses
               FROM missed_incidents
               WHERE fiscal_year = ? AND council_district = ? AND street_block_key IS NOT NULL
               GROUP BY ALL)
           WHERE addresses >= 3""",
        fy, district,
    )[0]
    d["zips_fixed"] = one("SELECT fixed_from_parcel + fixed_from_street_address FROM qc_zip_fixes")[0]
    return d


CSS = """
@page { size: Letter; margin: 0.4in 0.5in; }
* { box-sizing: border-box; }
:root {
  --ink: #0b0b0b; --ink-2: #52514e; --muted: #898781;
  --hair: #e1e0d9; --axis: #c3c2b7; --tile: #f4f4f1; --series: #2a78d6;
}
body { margin: 0; font-family: system-ui, "Segoe UI", sans-serif; color: var(--ink); background: #fff;
       font-size: 9pt; line-height: 1.35; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
h1 { font-size: 17pt; line-height: 1.15; margin: 0 0 3px; font-weight: 650; }
h2 { font-size: 10pt; margin: 0 0 5px; font-weight: 650; }
p { margin: 0 0 5px; }
.sub { color: var(--ink-2); font-size: 9.5pt; margin-bottom: 2px; }
.meta { color: var(--muted); font-size: 8pt; margin-bottom: 10px; }
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
.stat { background: var(--tile); border-radius: 6px; padding: 7px 9px; }
.stat b { display: block; font-size: 17pt; font-weight: 650; line-height: 1.1; }
.stat span { color: var(--ink-2); font-size: 8pt; display: block; margin-top: 2px; }
.points { margin: 0 0 10px; padding-left: 15px; }
.points li { margin-bottom: 2px; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin: 12px 0 10px; }
table.top { margin-bottom: 2px; }
table.top td:first-child { white-space: nowrap; }
table { width: 100%; border-collapse: collapse; font-size: 8pt; }
th { text-align: left; font-weight: 600; color: var(--ink-2); border-bottom: 1px solid var(--axis);
     padding: 2px 4px 3px; vertical-align: bottom; }
td { padding: 2px 4px; border-bottom: 1px solid var(--hair); vertical-align: top; }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.nowrap { white-space: nowrap; }
.note { color: var(--muted); font-size: 7.5pt; margin-top: 4px; }
svg { width: 100%; height: auto; display: block; }
svg .bar { fill: var(--series); }
svg .grid { stroke: var(--hair); stroke-width: 1; }
svg .axis { stroke: var(--axis); stroke-width: 1; }
svg .tick { fill: var(--muted); font-size: 8px; font-family: system-ui, "Segoe UI", sans-serif; }
svg .value { fill: var(--ink-2); font-size: 8.5px; font-weight: 600; font-family: system-ui, "Segoe UI", sans-serif; }
.notes { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; border-top: 1px solid var(--axis); padding-top: 8px; }
.notes ul { margin: 0; padding-left: 14px; font-size: 8pt; color: var(--ink-2); }
.notes li { margin-bottom: 2px; }
.foot { color: var(--muted); font-size: 7.5pt; margin-top: 8px; }
"""


def render(d: dict, district: str, fy: int, pulled, prepared_by: str) -> str:
    share = d["repeat_block_incidents"] / d["block_incidents"] if d["block_incidents"] else 0
    total_services = sum(n for _, n in d["services"]) or 1
    service_text = ", ".join(
        f"{esc(s.lower())} {round(n / total_services * 100)}%" for s, n in d["services"] if n / total_services >= 0.05
    )
    lead = d["top"][0] if d["top"] else None
    peak_year = max(d["by_year"], key=lambda r: r[1])[0] if d["by_year"] else None

    points = [f"<li><b>{num(len(d['running']))} blocks</b> were repeat-miss blocks in each of the last three fiscal years "
              f"({fy - 2}, {fy - 1} and {fy}).</li>"]
    if lead:
        points.append(
            f"<li>The <b>{esc(nice_street(lead[0]))}</b> had {num(lead[3])} missed pickups reported across "
            f"{num(lead[2])} different weeks, the {ordinal(lead[6])}-most of the {num(d['city_blocks'])} blocks in the city "
            f"with any miss.</li>"
        )
    points.append(f"<li>By service: {service_text}.</li>")
    points.append(
        f"<li><b>{num(d['street_wide'])} times</b>, three or more addresses on one block reported the same service missed "
        f"in the same week, which looks more like a skipped street than one household's problem.</li>"
    )

    top_rows = "".join(
        f"<tr><td>{esc(nice_street(r[0]))}</td><td>{esc(r[1])}</td><td class='n'>{num(r[2])}</td>"
        f"<td class='n'>{num(r[3])}</td><td class='n'>{num(r[4])}</td><td>{esc(r[5])}</td></tr>"
        for r in d["top"]
    )
    running_rows = "".join(
        f"<tr><td>{esc(nice_street(r[0]))}</td><td>{esc(r[1])}</td><td class='n'>{num(r[2])}</td></tr>"
        for r in d["running"][:7]
    )
    more = len(d["running"]) - 7
    chart = column_chart(d["by_year"], {peak_year, fy})

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>District {esc(district)} repeat missed pickups, fiscal {fy}</title>
<style>{CSS}</style></head>
<body>
<h1>Repeat missed pickups in District {esc(district)}</h1>
<p class="sub">What the City of Charlotte's public 311 data shows for fiscal {fy} (July {fy - 1} to June {fy})</p>
<p class="meta">{esc(prepared_by)} · Data downloaded {pulled:%B} {pulled.day}, {pulled.year}</p>

<div class="stats">
  <div class="stat"><b>{num(d['reports'])}</b><span>missed-pickup reports to 311</span></div>
  <div class="stat"><b>{num(d['addresses'])}</b><span>addresses reported at least one miss</span></div>
  <div class="stat"><b>{num(d['repeat_blocks'])}</b><span>repeat-miss blocks: misses reported in 3 or more separate weeks</span></div>
  <div class="stat"><b>{round(share * 100)}%</b><span>of the district's missed-pickup incidents came from those blocks</span></div>
</div>

<ul class="points">{"".join(points)}</ul>

<h2>The 10 blocks with the most incidents, fiscal {fy}</h2>
<table class="top"><thead><tr><th>Street block</th><th>ZIP</th><th class="n">Weeks with a miss</th><th class="n">Incidents</th>
<th class="n">Addresses reporting</th><th>Services</th></tr></thead><tbody>{top_rows}</tbody></table>
{f'<p class="note">Ties are ordered by weeks with a miss. {num(d["tied_out"])} more blocks also had {num(d["top"][-1][3])} incidents.</p>' if d["tied_out"] > 0 else ''}

<div class="cols">
  <div>
    <h2>Repeat-miss blocks by fiscal year</h2>
    {chart}
    <p class="note">Ups and downs also reflect how many residents use 311, not only how well pickups go.</p>
  </div>
  <div>
    <h2>Repeat-miss blocks three years running</h2>
    <table><thead><tr><th>Street block</th><th>ZIP</th><th class="n">Incidents, {fy - 2} to {fy}</th></tr></thead>
    <tbody>{running_rows}</tbody></table>
    {f'<p class="note">And {more} more.</p>' if more > 0 else ''}
  </div>
</div>

<div class="notes">
  <div>
    <h2>How to read this</h2>
    <ul>
      <li>A <b>report</b> is one 311 request saying a pickup was missed. An <b>incident</b> is one address, one service,
      one week: two reports about the same missed pickup count once.</li>
      <li>A <b>repeat-miss block</b> had incidents in 3 or more separate weeks of the fiscal year.</li>
      <li>Reports are not confirmed misses. Blocks where residents call more can look worse without being served worse.</li>
      <li>Street blocks only, never house numbers. {num(d['zips_fixed'])} ZIP codes that looked mistyped were matched to
      the ZIP used for the same parcel or street address elsewhere in the data.</li>
    </ul>
  </div>
  <div>
    <h2>What would make this more useful</h2>
    <ul>
      <li>A close date or status for each request, to see how quickly misses are resolved. The public data has neither.</li>
      <li>The collection day or route for each block, to tell a route problem from a one-off.</li>
      <li>Whether crews confirm a miss, and the reason when they do.</li>
      <li>A contact in Solid Waste Services who could say whether this view helps.</li>
    </ul>
  </div>
</div>

<p class="foot">Source: City of Charlotte Open Data, 311 Service Requests (all requests since July 2016).
Method and code available on request.</p>
</body></html>
"""


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def to_pdf(page: Path, pdf: Path) -> bool:
    edge = next((p for p in EDGE_PATHS if p.exists()), None) or (shutil.which("msedge") and Path(shutil.which("msedge")))
    if not edge:
        print("Microsoft Edge not found; wrote the HTML page only.")
        return False
    # Edge's launcher can return before the PDF is written, so wait for the
    # file to appear and stop growing.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        subprocess.run(
            [str(edge), "--headless", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}",
             "--no-pdf-header-footer", "--print-to-pdf-no-header", f"--print-to-pdf={pdf}", page.as_uri()],
            check=True, capture_output=True, timeout=120,
        )
        last_size, deadline = -1, time.monotonic() + 60
        while time.monotonic() < deadline:
            size = pdf.stat().st_size if pdf.exists() else -1
            if size > 0 and size == last_size:
                break
            last_size = size
            time.sleep(1)
    return pdf.exists() and pdf.stat().st_size > 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--district", default="1", help="council district (default 1)")
    parser.add_argument("--fy", type=int, help="fiscal year (default: the last complete one)")
    parser.add_argument("--prepared-by", default="Prepared by a Charlotte resident as volunteer work",
                        help="the 'prepared by' line under the title")
    args = parser.parse_args()

    pulled, _ = pull_date()
    fy = args.fy or fiscal_year(pulled) - 1
    con = duckdb.connect(str(DATABASE), read_only=True)
    try:
        data = gather(con, args.district, fy)
    finally:
        con.close()

    OUTPUT.mkdir(exist_ok=True)
    page = OUTPUT / f"District_{args.district}_repeat_misses_FY{fy}.html"
    page.write_text(render(data, args.district, fy, pulled, args.prepared_by), encoding="utf-8")
    pdf = page.with_suffix(".pdf")
    if pdf.exists():
        pdf.unlink()
    made = to_pdf(page, pdf)
    print(f"Wrote {page.relative_to(ROOT)}" + (f" and {pdf.relative_to(ROOT)}" if made else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
