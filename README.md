# Charlotte 311: first cut

A first look at the City of Charlotte's public 311 service requests (about 3.5 million since July 2016). The main question: where do residents keep reporting missed trash and recycling pickups? The project also produces clean tables for a Power BI report.

The plan and background are in [charlotte-311-handoff.md](charlotte-311-handoff.md).

## What you get

| File | What it is |
|---|---|
| `output/preview.html` | Double-click to open. Headline numbers, repeat-miss street blocks, the district picture, data checks and caveats. |
| `powerbi/` | Tables to load into Power BI Desktop, explained in [powerbi/DATA_DICTIONARY.md](powerbi/DATA_DICTIONARY.md). |
| `output/District_1_repeat_misses_FY2026.pdf` | A one-page summary for a council district office: street blocks only. |
| `output/local/` | Address-level detail. **Stays on this computer.** Not for sharing. |

None of the data goes into git. The only things built from it that do are the two report screenshots below, which show street blocks at most.

## The Power BI report

Built by hand in Power BI Desktop from the tables in `powerbi/`, following [powerbi/WALKTHROUGH.md](powerbi/WALKTHROUGH.md).

![Overview page: requests by district, type and year](powerbi/Report%20Overview.png)

![Repeat misses page, fiscal 2026, District 1](powerbi/Report%20Repeat%20Misses%20District%201.png)

## How it runs

Claude runs these. They are listed so anyone can repeat the work.

```
uv sync
uv run python -m clt311.download    # about 35 minutes; can be stopped and rerun
uv run python -m clt311.build       # about a minute
uv run python -m clt311.summary --district 1   # one-page PDF, needs Microsoft Edge
```

1. **Download** (`src/clt311/download.py`). Pages through the city's public data service 7,500 rows at a time, with a one-second pause between requests. Each page is saved as a Parquet file in `data/raw/`. It records the server's row count at the start and the end.
2. **Build** (`src/clt311/build.py`). Runs the SQL files in `sql/` in order inside a DuckDB database:
   - `01_clean.sql`: one tidy requests table, with street blocks and plain-language request groups.
   - `02_quality.sql`: data checks.
   - `03_repeat_miss.sql`: the repeat-miss finder.
   - `04_district.sql`: the district picture.
   - `05_powerbi.sql`: the Power BI tables.

   It then writes the address-level file and the preview page (`src/clt311/preview.py`).

## Definitions

- **Missed-collection report.** A 311 request of type MISSED GARBAGE, MISSED RECYCLING, MISSED YARD WASTE, MISSED BULKY ITEM or MISSED BUSINESS GARBAGE.
- **Incident.** One address, one service, one week (weeks start Monday). Two reports about the same missed pickup in the same week count once.
- **Repeat-miss address.** 3 or more incidents in one fiscal year.
- **Repeat-miss street block.** Misses on 3 or more separate weeks in one fiscal year, at any of its addresses.
- **Street-wide miss.** 3 or more addresses on the same block reporting the same service missed in the same week: more like a skipped street than one household's problem.
- **Street block.** The hundred-block of a house number on a street, within a ZIP code: "1700 block of S MINT ST (28203)".
- **Fiscal year.** July to June: July 2025 to June 2026 is fiscal 2026.

## Findings about the data itself

- **Times are Eastern clock time stored as if they were UTC.** Read as stored, requests peak 8 a.m. to 4 p.m. on weekdays, so they are used as stored with no time-zone shift. (The handoff assumed real UTC; the data says otherwise.)
- **The city's fiscal-year labels agree with the dates read as stored** on every row, which supports the reading above.
- **`BLOCK_NO` is the house number,** not a block. Street blocks are worked out from it. 78 house numbers are impossible (above 99,999) and are treated as missing.
- **Some ZIP codes are mistyped.** 4,037 rows have a ZIP that can't be a Charlotte-area ZIP (28000 to 28299): typos such as 29209, a South Carolina ZIP, for 28209, or ZIPs cut short such as 282. 981 are corrected, because the same county parcel (844) or, failing that, the same street address in the same council district (137) appears elsewhere in the data with exactly one Charlotte-area ZIP. The other 3,056 are left as entered. The original ZIP is kept alongside. One typo had split District 1's worst block for fiscal 2026, the 700 block of Marsh Rd, into two smaller rows.
- **Request numbers are unique**: 3,464,403 rows, 3,464,403 numbers.
- **"311 DOCUMENT" requests are filed under Housing and Neighborhood Services** but are residents asking for documents. They get their own group.
- **"NON_RECYCLABLE ITEMS" is very likely bulky-item pickup** (some carry the title "Generated Multiplex Bulky"). It is about two-thirds of all requests. Many are created in batches at 11:30 p.m.
- **The data appears to refresh nightly.** The November 12, 2026 pull ran to early on November 11.
- **No close date or status** is published, so this shows demand, not how fast the city responds.

## Rules

- A report is not a confirmed miss. Neighborhoods that call more will look worse without being served worse.
- Anything meant for other people shows street blocks at most, never a house number. For housing, neighborhood-code and police requests, district and neighborhood only.
- Free-text request titles are never shown: residents type into them.
