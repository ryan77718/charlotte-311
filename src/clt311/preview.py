"""Write output/preview.html: one self-contained page to open by double-clicking.

Shows street blocks at most. No house numbers, full addresses or free text.
"""

from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "output" / "preview.html"
MANIFEST = ROOT / "data" / "raw" / "_manifest.json"

# Requests per fiscal year from the scoping check on 2026-11-12 (handoff file).
HANDOFF_FY_COUNTS = {
    2017: 299_039, 2018: 309_721, 2019: 324_694, 2020: 295_923, 2021: 352_631,
    2022: 326_135, 2023: 342_427, 2024: 344_653, 2025: 355_634, 2026: 368_099,
}


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def num(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:,.1f}"
    return f"{value:,}"


def pct(value, digits: int = 1) -> str:
    return "–" if value is None else f"{value * 100:.{digits}f}%"


def table(headers: list[str], rows: list[list], numeric: set[int] | None = None, caption: str = "") -> str:
    numeric = numeric or set()
    head = "".join(f'<th class="{"n" if i in numeric else ""}">{esc(h)}</th>' for i, h in enumerate(headers))
    body = []
    for row in rows:
        cells = "".join(f'<td class="{"n" if i in numeric else ""}">{cell}</td>' for i, cell in enumerate(row))
        body.append(f"<tr>{cells}</tr>")
    cap = f"<caption>{esc(caption)}</caption>" if caption else ""
    return f'<div class="scroll"><table>{cap}<thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def bars(items: list[tuple[str, int]], note: str = "") -> str:
    top = max((v for _, v in items), default=0) or 1
    rows = "".join(
        f'<div class="bar-row"><span class="bar-label">{esc(label)}</span>'
        f'<span class="bar-track"><span class="bar" style="width:{value / top * 100:.1f}%"></span></span>'
        f'<span class="bar-value">{num(value)}</span></div>'
        for label, value in items
    )
    extra = f'<p class="note">{esc(note)}</p>' if note else ""
    return f'<div class="bars">{rows}</div>{extra}'


def stat(value: str, label: str) -> str:
    return f'<div class="stat"><div class="stat-value">{value}</div><div class="stat-label">{esc(label)}</div></div>'


def write(database: Path, *, headline_fy: int, pulled: dt.date, finished: bool) -> Path:
    con = duckdb.connect(str(database), read_only=True)
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    one = lambda sql: con.execute(sql).fetchone()  # noqa: E731
    fy = headline_fy
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    # ---------- headline numbers ----------
    total_rows = one("SELECT count(*) FROM requests")[0]
    fy_requests, fy_solid_waste = one(
        f"SELECT count(*), count(*) FILTER (WHERE department = 'Solid Waste Services') "
        f"FROM requests WHERE fiscal_year_from_date = {fy}"
    )
    fy_reports = one(f"SELECT count(*) FROM missed_reports WHERE fiscal_year_from_date = {fy}")[0]
    fy_incidents, fy_addresses, fy_repeat_addresses = one(
        f"SELECT sum(incidents), count(*), count(*) FILTER (WHERE is_repeat_address) "
        f"FROM missed_by_address_fy WHERE fiscal_year = {fy}"
    )
    fy_blocks, fy_repeat_blocks = one(
        f"SELECT count(*), count(*) FILTER (WHERE is_repeat_block) FROM missed_by_block_fy WHERE fiscal_year = {fy}"
    )
    conc = {
        level: (units, share1, share5, singles)
        for level, units, share1, share5, singles in q(
            f"SELECT level, units_with_a_miss, share_top_1pct, share_top_5pct, units_with_one_incident "
            f"FROM missed_concentration WHERE fiscal_year = {fy}"
        )
    }
    repeat_incident_share = one(
        f"SELECT sum(incidents) FILTER (WHERE is_repeat_address) / sum(incidents) "
        f"FROM missed_by_address_fy WHERE fiscal_year = {fy}"
    )[0]
    no_address_reports = one(
        f"SELECT count(*) FROM missed_reports WHERE fiscal_year_from_date = {fy} AND address_key IS NULL"
    )[0]

    # ---------- repeat-miss street blocks ----------
    top_blocks = q(
        f"""SELECT rank_in_city, street_block, zip_code, council_district, weeks_with_a_miss, incidents, reports,
                   addresses_reporting, repeat_addresses, most_addresses_in_one_week, services
            FROM missed_by_block_fy WHERE fiscal_year = {fy} AND is_repeat_block
            ORDER BY rank_in_city, street_block LIMIT 25"""
    )
    clusters = one(
        f"SELECT cluster_block_weeks, incidents_in_clusters, incidents_with_a_block, share_in_clusters "
        f"FROM missed_clusters WHERE fiscal_year = {fy}"
    ) or (0, 0, 0, None)
    cluster_trend = q("SELECT fiscal_year, share_in_clusters FROM missed_clusters ORDER BY 1")
    weeks_spread = q(
        f"""SELECT CASE WHEN weeks_with_a_miss >= 6 THEN '6 or more' ELSE CAST(weeks_with_a_miss AS VARCHAR) END AS w,
                   count(*) FROM missed_by_block_fy WHERE fiscal_year = {fy} GROUP BY 1 ORDER BY min(weeks_with_a_miss)"""
    )

    # ---------- districts ----------
    district_miss = q(
        f"""SELECT coalesce(m.council_district, 'none'), t.requests, m.incidents, m.reports, m.addresses_with_a_miss,
                   m.repeat_addresses, m.blocks_with_a_miss, m.repeat_blocks
            FROM missed_by_district_fy m
            LEFT JOIN district_trend t ON t.council_district IS NOT DISTINCT FROM m.council_district AND t.fiscal_year = m.fiscal_year
            WHERE m.fiscal_year = {fy}
            ORDER BY m.council_district NULLS LAST"""
    )
    trend_services = [r[0] for r in q("SELECT DISTINCT service FROM missed_trend ORDER BY service")]
    trend = q(
        f"""PIVOT (SELECT fiscal_year, service, incidents FROM missed_trend WHERE fiscal_year >= 2017)
            ON service IN ({", ".join("'" + s.replace("'", "''") + "'" for s in trend_services)})
            USING sum(incidents) ORDER BY fiscal_year"""
    )
    trend_totals = dict(q("SELECT fiscal_year, sum(incidents) FROM missed_trend GROUP BY 1"))
    by_month = q(
        f"""SELECT month_name, sum(incidents) FROM missed_by_month WHERE fiscal_year = {fy}
            GROUP BY month_name, calendar_month
            ORDER BY CASE WHEN calendar_month >= 7 THEN calendar_month - 6 ELSE calendar_month + 6 END"""
    )
    by_weekday = q(
        f"SELECT weekday, incidents FROM missed_by_weekday WHERE fiscal_year = {fy} ORDER BY weekday_no"
    )
    districts = [r[0] for r in q("SELECT DISTINCT council_district FROM district_trend WHERE council_district IS NOT NULL ORDER BY 1")]
    district_years = q(
        f"""PIVOT (SELECT fiscal_year, coalesce(council_district, 'none') AS d, requests FROM district_trend
                   WHERE fiscal_year BETWEEN 2017 AND {fy})
            ON d IN ({", ".join(repr(d) for d in districts)}, 'none') USING sum(requests) ORDER BY fiscal_year"""
    )
    district_groups = q(
        f"""WITH g AS (
                SELECT council_district, type_group, requests,
                       rank() OVER (PARTITION BY council_district ORDER BY requests DESC) AS r,
                       requests / sum(requests) OVER (PARTITION BY council_district) AS share
                FROM district_groups WHERE fiscal_year = {fy} AND council_district IS NOT NULL)
            SELECT council_district, string_agg(type_group || ' ' || round(share * 100)::INT || '%', ' · ' ORDER BY r)
            FROM g WHERE r <= 4 GROUP BY 1 ORDER BY 1"""
    )

    # ---------- data checks ----------
    cursor = con.execute("SELECT * FROM qc_summary")
    s = dict(zip([d[0] for d in cursor.description], cursor.fetchone()))
    fy_counts = q("SELECT fiscal_year, requests, label_disagrees_with_date FROM qc_fiscal_years ORDER BY 1")
    duplicates = one("SELECT count(*), coalesce(sum(copies), 0) FROM qc_duplicate_request_numbers")
    duplicate_kinds = one(
        "SELECT count(*) FILTER (WHERE different_types = 1 AND different_times = 1 AND different_addresses <= 1), "
        "count(*) FILTER (WHERE different_types > 1 OR different_times > 1 OR different_addresses > 1) "
        "FROM qc_duplicate_request_numbers"
    )
    future = q("SELECT received_at, fiscal_year, department, request_type FROM qc_future_dates LIMIT 10")
    blanks = q("SELECT field, blank_rows FROM qc_blanks WHERE blank_rows > 0 ORDER BY blank_rows DESC")
    lifespans = q(
        f"""SELECT department, request_type, requests, first_fiscal_year, last_fiscal_year
            FROM qc_type_lifespans
            WHERE requests >= 500 AND (first_fiscal_year > 2017 OR last_fiscal_year < {fy})
            ORDER BY requests DESC LIMIT 20"""
    )
    missing_district = q(
        f"""SELECT department, sum(missing_district), sum(requests), sum(missing_district) / sum(requests)
            FROM qc_missing_district WHERE fiscal_year = {fy} GROUP BY 1 HAVING sum(missing_district) > 0
            ORDER BY 2 DESC LIMIT 8"""
    )
    hours = q("SELECT hour_as_stored, requests FROM qc_hour_of_day ORDER BY 1")
    clock = q("SELECT clock_time, request_type, requests FROM qc_common_clock_times LIMIT 5")
    staff_missed = one(
        f"SELECT count(*) FILTER (WHERE staff_reported), count(*) FROM missed_reports WHERE fiscal_year_from_date = {fy}"
    )
    missed_types = q("SELECT request_type, count(*) FROM missed_reports GROUP BY 1 ORDER BY 2 DESC")
    cities = q("SELECT city, requests, no_council_district FROM qc_city_values ORDER BY requests DESC")
    zips = one("SELECT zip_looks_wrong, fixed_from_parcel, fixed_from_street_address, left_as_entered FROM qc_zip_fixes")
    zip_examples = q("SELECT zip_code_as_entered, zip_code, requests FROM qc_zip_fix_examples LIMIT 5")
    zip_missed_fy = one(
        f"SELECT count(*) FROM missed_reports WHERE zip_fixed_from IS NOT NULL AND fiscal_year_from_date = {fy}"
    )[0]
    con.close()

    server_end = manifest.get("server_count_at_end") or manifest.get("server_count_at_start")
    reconciled = finished and total_rows == server_end

    # ---------- page ----------
    sections = []

    status = (
        f'<p class="ok">Row count matches the server: {num(total_rows)} rows.</p>'
        if reconciled
        else f'<p class="warn">Built from {num(total_rows)} rows; the server reported {num(server_end)}. '
        + ("The download had not finished." if not finished else "These do not match yet: see Data checks.")
        + "</p>"
    )

    sections.append(f"""
<section>
  <h2>Fiscal {fy} at a glance</h2>
  <p class="sub">July {fy - 1} to June {fy}, the last complete fiscal year.</p>
  <div class="stats">
    {stat(num(fy_requests), "311 requests")}
    {stat(pct(fy_solid_waste / fy_requests if fy_requests else None, 0), "went to Solid Waste Services")}
    {stat(num(fy_reports), "missed-collection reports")}
    {stat(num(fy_incidents), "missed-collection incidents (address + service + week)")}
    {stat(num(fy_addresses), "addresses that reported a miss")}
    {stat(num(fy_repeat_addresses), "repeat-miss addresses (3 or more incidents)")}
    {stat(num(fy_repeat_blocks), "repeat-miss street blocks (misses on 3 or more weeks)")}
    {stat(pct(conc.get("street blocks", (0, None))[1]), "of incidents come from the top 1% of street blocks")}
  </div>
  {status}
</section>""")

    block_units, block_share1, block_share5, block_singles = conc.get("street blocks", (0, None, None, 0))
    addr_units, addr_share1, addr_share5, addr_singles = conc.get("addresses", (0, None, None, 0))
    sections.append(f"""
<section>
  <h2>Repeat misses</h2>
  <p>In fiscal {fy}, {num(fy_addresses)} addresses reported at least one missed collection.
  {num(addr_singles)} of them ({pct(addr_singles / addr_units if addr_units else None, 0)}) reported only one incident all year.
  {num(fy_repeat_addresses)} addresses had three or more, and between them they account for
  {pct(repeat_incident_share)} of the year's incidents.</p>
  <p>At street-block level: {num(block_units)} blocks had a miss. The top 1% of them account for
  {pct(block_share1)} of incidents, and the top 5% for {pct(block_share5)}.
  For addresses, the top 1% account for {pct(addr_share1)} and the top 5% for {pct(addr_share5)}.</p>
  <h3>Street-wide misses</h3>
  <p>Sometimes several neighbors on one block report the same service missed in the same week, which looks like a skipped street
  rather than one household's problem. In fiscal {fy} that happened {num(clusters[0])} times (3 or more addresses, same block,
  service and week), covering {num(clusters[1])} incidents: {pct(clusters[3])} of all incidents with a known block.</p>
  <p class="note">Share of incidents in street-wide clusters by year: {" · ".join(f"{y}: {pct(v)}" for y, v in cluster_trend)}</p>
  <h3>Street blocks by number of weeks with a miss, fiscal {fy}</h3>
  {bars([(f"{w} week" + ("" if w == "1" else "s"), n) for w, n in weeks_spread])}
  <h3>The 25 street blocks with the most incidents, fiscal {fy}</h3>
  {table(["Rank", "Street block", "ZIP", "District", "Weeks with a miss", "Incidents", "Reports", "Addresses reporting", "Repeat addresses", "Most addresses in one week", "Services"],
         [[num(r[0]), esc(r[1]), esc(r[2]), esc(r[3]), num(r[4]), num(r[5]), num(r[6]), num(r[7]), num(r[8]), num(r[9]), esc(r[10])] for r in top_blocks],
         numeric={0, 4, 5, 6, 7, 8, 9})}
  <p class="note">Only blocks with misses on three or more separate weeks are listed. An incident is one address, one service, one week.
  {"Every missed-collection report that year had an address." if not no_address_reports else
   f"{num(no_address_reports)} of the year's reports had no address and are left out of address and block counts."}</p>
</section>""")

    trend_rows = []
    for row in trend:
        year = row[0]
        label = f"{year}" + (" (part year)" if year > fy else "")
        trend_rows.append([esc(label)] + [num(v) for v in row[1:]] + [num(trend_totals.get(year))])
    full_years = {y: n for y, n in trend_totals.items() if 2017 <= y <= fy}
    peak_year = max(full_years, key=full_years.get) if full_years else None
    trend_sentence = (
        f"Missed-collection incidents went from {num(full_years.get(2017))} in fiscal 2017 to a peak of "
        f"{num(full_years.get(peak_year))} in fiscal {peak_year}, and were {num(full_years.get(fy))} in fiscal {fy}. "
        "Changes like these can come from how requests are recorded and how many people use 311, not only from service."
        if peak_year else ""
    )
    sections.append(f"""
<section>
  <h2>Missed collections over time</h2>
  <p>{trend_sentence}</p>
  {table(["Fiscal year"] + trend_services + ["All"], trend_rows, numeric=set(range(1, len(trend_services) + 2)),
         caption="Incidents per fiscal year and service")}
  <div class="two">
    <div><h3>By month reported, fiscal {fy}</h3>{bars(by_month)}</div>
    <div><h3>By day of the week reported, fiscal {fy}</h3>
    {bars(by_weekday, "Day reported is not the collection day: a Monday report may be about the Friday before.")}</div>
  </div>
</section>""")

    sections.append(f"""
<section>
  <h2>By council district, fiscal {fy}</h2>
  {table(["District", "All 311 requests", "Missed incidents", "Missed reports", "Addresses with a miss", "Repeat addresses", "Blocks with a miss", "Repeat blocks"],
         [[esc(r[0])] + [num(v) for v in r[1:]] for r in district_miss], numeric=set(range(1, 8)))}
  <p class="note">Raw counts. Districts differ in size and in how much residents call, so these are not rates.</p>
  <h3>What each district asks 311 for, fiscal {fy}</h3>
  {table(["District", "Top four groups, share of the district's requests"],
         [[esc(d), esc(g)] for d, g in district_groups])}
  <h3>All 311 requests by district and year</h3>
  {table(["Fiscal year"] + [f"District {d}" for d in districts] + ["No district"],
         [[esc(r[0])] + [num(v) for v in r[1:]] for r in district_years], numeric=set(range(1, len(districts) + 2)))}
</section>""")

    handoff_rows = []
    for year, count, disagree in fy_counts:
        expected = HANDOFF_FY_COUNTS.get(year)
        diff = "" if expected is None else f"{count - expected:+,}"
        handoff_rows.append([esc(year), num(count), num(expected), diff, num(disagree)])

    checks = [
        f"<li><b>Rows.</b> {num(total_rows)} downloaded; the server reported {num(manifest.get('server_count_at_start'))} when the download began"
        + (f" and {num(manifest.get('server_count_at_end'))} when it ended." if manifest.get("server_count_at_end") else ".")
        + "</li>",
        (
            f"<li><b>Request numbers.</b> Every one of the {num(s['rows'])} rows has its own request number: no duplicates.</li>"
            if duplicates[0] == 0
            else f"<li><b>Request numbers.</b> {num(s['distinct_request_numbers'])} different request numbers across {num(s['rows'])} rows. "
            f"{num(duplicates[0])} numbers appear more than once ({num(duplicates[1])} rows); "
            f"{num(duplicate_kinds[0])} of those are exact repeats of the same request and {num(duplicate_kinds[1])} differ in type, time or address.</li>"
        ),
        f"<li><b>Dates.</b> {num(s['received_before_fy2017'])} before July 2016; {num(s['received_after_pull_date'])} dated after the download day "
        f"({pulled:%B %d, %Y}). {num(s['fiscal_year_disagrees_with_date'])} rows carry a fiscal-year label that does not match their date.</li>",
        f"<li><b>Times are Eastern clock time, not UTC.</b> The city's timestamps, read as stored, peak 8 a.m. to 4 p.m. on weekdays "
        f"(chart below). They are used as stored, with no time-zone shift.</li>",
        f"<li><b>Council district.</b> {num(s['missing_council_district'])} rows ({pct(s['missing_council_district'] / s['rows'])}) have none.</li>",
        f"<li><b>Address.</b> {num(s['missing_address'])} rows have no address; {num(s['missing_house_number'])} have no usable house number, "
        f"so no street block. That includes {num(s['implausible_house_number'])} impossible house numbers (above 99,999, such as 8,742,212), "
        f"which look like typos.</li>",
        f"<li><b>ZIP codes.</b> {num(zips[0])} rows have a ZIP that can't be a Charlotte-area ZIP (28000 to 28299): "
        f"a typo such as 29209, a South Carolina ZIP, or a ZIP cut short such as 282. "
        f"{num(zips[1] + zips[2])} were corrected because the same county parcel ({num(zips[1])}) or, failing that, the same "
        f"street address in the same council district ({num(zips[2])}) appears elsewhere with exactly one Charlotte-area ZIP. "
        f"The other {num(zips[3])} are left as entered. Most common corrections: "
        + "; ".join(f"{esc(a)} to {esc(b)} ({num(n)})" for a, b, n in zip_examples)
        + f". {num(zip_missed_fy)} of fiscal {fy}'s missed-collection reports were among those corrected.</li>",
        f"<li><b>Town.</b> {num(s['outside_charlotte_or_blank_city'])} rows give a town other than Charlotte, or none: "
        + "; ".join(f"{esc(c or 'blank')} {num(n)}" for c, n, _ in [r for r in cities if r[0] != "CHARLOTTE"][:6]) + ".</li>",
        f"<li><b>Staff-entered.</b> {num(s['staff_reported'])} rows are marked as observed by city staff in the field rather than reported by residents. "
        f"In fiscal {fy}, {num(staff_missed[0])} of {num(staff_missed[1])} missed-collection reports were staff-entered.</li>",
        f"<li><b>Missed-collection types used.</b> " + "; ".join(f"{esc(t)} ({num(n)})" for t, n in missed_types) + ".</li>",
    ]

    sections.append(f"""
<section>
  <h2>Data checks</h2>
  <ul class="checks">{"".join(checks)}</ul>
  <h3>Requests per fiscal year, against the scoping check</h3>
  {table(["Fiscal year (city's label)", "Downloaded", "Scoping check, Nov 12", "Difference", "Label disagrees with date"],
         handoff_rows, numeric={1, 2, 3, 4})}
  {"<h3>Rows dated after the download day</h3>" + table(["Received", "Fiscal year", "Department", "Request type"],
     [[esc(r[0]), esc(r[1]), esc(r[2]), esc(r[3])] for r in future]) if future else ""}
  <h3>Blank values by field</h3>
  {table(["Field", "Blank rows", "Share"], [[esc(f), num(n), pct(n / s["rows"])] for f, n in blanks], numeric={1, 2})}
  <h3>Request types that start late or stop early (500+ requests)</h3>
  <p class="note">Often a rename rather than a new or discontinued service.</p>
  {table(["Department", "Request type", "Requests", "First year", "Last year"],
         [[esc(r[0]), esc(r[1]), num(r[2]), esc(r[3]), esc(r[4])] for r in lifespans], numeric={2})}
  <h3>Missing council district by department, fiscal {fy}</h3>
  {table(["Department", "No district", "Requests", "Share"],
         [[esc(r[0]), num(r[1]), num(r[2]), pct(r[3])] for r in missing_district], numeric={1, 2, 3})}
  <div class="two">
    <div><h3>Weekday requests by hour, as stored</h3>{bars([(f"{h:02d}:00", n) for h, n in hours])}</div>
    <div><h3>Most common clock times</h3>
    {table(["Time", "Request type", "Requests"], [[esc(r[0]), esc(r[1]), num(r[2])] for r in clock], numeric={2})}
    <p class="note">Thousands of records at one clock time suggest records created in a batch, not typed in by people.</p></div>
  </div>
</section>""")

    sections.append("""
<section>
  <h2>What this data cannot tell you</h2>
  <ul>
    <li><b>A report is not a confirmed miss.</b> The data counts what people told 311. Neighborhoods that call more will look worse without being served worse.</li>
    <li><b>This shows demand, not performance.</b> The public data has no close date and no status, so nobody outside the city can say how fast requests are handled or how many are still open.</li>
    <li><b>The day reported is not the collection day.</b></li>
    <li><b>The city may already track all of this internally.</b> What is missing is a public view, not necessarily the knowledge.</li>
    <li><b>"Bulky item pickup" is a reading of the data, not a city definition.</b> "Non-recyclable items" requests carry titles such as "Generated Multiplex Bulky", which points that way.</li>
    <li><b>Privacy.</b> This page shows street blocks at most. Address-level detail stays in a local file on this computer.</li>
  </ul>
</section>""")

    built = dt.datetime.now().strftime("%B %d, %Y at %I:%M %p")
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Charlotte 311 First Look</title>
<style>
:root {{
  --bg: #fbfaf7; --fg: #1d1f21; --muted: #5f6368; --line: #e3e0d8; --card: #ffffff;
  --accent: #1f5f8b; --bar: #7aa6c8; --ok: #2f6b3a; --warn: #8a5a00;
}}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg: #16181b; --fg: #e8e6e1; --muted: #a2a6ab; --line: #2e3237; --card: #1d2024;
          --accent: #8fbfe3; --bar: #4f7fa6; --ok: #8fcf98; --warn: #e3b25a; }}
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }}
main {{ max-width: 1080px; margin: 0 auto; padding: 32px 16px 64px; }}
h1 {{ font-size: 28px; margin: 0 0 4px; }}
h2 {{ font-size: 21px; margin: 0 0 8px; color: var(--accent); }}
h3 {{ font-size: 15px; margin: 24px 0 8px; }}
section {{ background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 20px; margin: 20px 0; }}
.sub, .note, header p {{ color: var(--muted); }}
.note {{ font-size: 13px; }}
.stats {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 12px; margin: 12px 0; }}
.stat {{ border: 1px solid var(--line); border-radius: 8px; padding: 12px; }}
.stat-value {{ font-size: 24px; font-weight: 650; font-variant-numeric: tabular-nums; }}
.stat-label {{ color: var(--muted); font-size: 13px; }}
.scroll {{ overflow-x: auto; }}
table {{ border-collapse: collapse; width: 100%; font-size: 13.5px; }}
caption {{ text-align: left; color: var(--muted); padding-bottom: 6px; }}
th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }}
th {{ font-weight: 600; white-space: nowrap; }}
td.n, th.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
.bars {{ display: grid; gap: 4px; }}
.bar-row {{ display: grid; grid-template-columns: 110px 1fr 70px; gap: 8px; align-items: center; font-size: 13px; }}
.bar-track {{ background: var(--line); border-radius: 3px; height: 12px; overflow: hidden; }}
.bar {{ display: block; height: 100%; background: var(--bar); }}
.bar-value {{ text-align: right; font-variant-numeric: tabular-nums; }}
.two {{ display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }}
@media (max-width: 760px) {{ .two {{ grid-template-columns: 1fr; }} }}
.ok {{ color: var(--ok); }} .warn {{ color: var(--warn); font-weight: 600; }}
ul.checks li {{ margin-bottom: 6px; }}
</style>
</head>
<body>
<main>
<header>
  <h1>Charlotte 311: first look</h1>
  <p>City of Charlotte public 311 service requests, July 2016 to {pulled:%B %Y}. Downloaded {pulled:%B %d, %Y}; page built {built}.
  Source: the city's open data service (ServiceRequests311).</p>
</header>
{"".join(sections)}
</main>
</body>
</html>
"""
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(page, encoding="utf-8")
    return PAGE
