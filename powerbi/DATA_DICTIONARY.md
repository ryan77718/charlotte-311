# Power BI tables: data dictionary

The build writes these files into this folder. They come from the City of Charlotte's public 311 service requests (July 2016 onward) and are rebuilt each time `uv run python -m clt311.build` runs.

The layout is a star: one table of requests in the middle, with lookup tables for request types, places and dates around it.

```
request_types ──┐
                │
places ─────────┼── requests
                │
dates ──────────┘

missed_street_blocks   (summary table, stands alone)
```

## Relationships to set in Power BI

| From (many) | To (one) | Column |
|---|---|---|
| `requests` | `request_types` | `request_type_id` |
| `requests` | `places` | `place_id` |
| `requests` | `dates` | `date` |

## Privacy

There are no house numbers, full addresses, coordinates or free-text titles anywhere in these files.

- The smallest place is a street hundred-block, such as "3200 block of LIBETH ST".
- For Housing and Neighborhood Services requests (code complaints about a property) and Police requests, the street and street block are left blank. Those rows show district, neighborhood area and ZIP only.

## requests.parquet

One row per 311 request. About 3.5 million rows.

| Column | Meaning |
|---|---|
| `request_no` | The city's request number. A few numbers appear on more than one row (see the data checks on the preview page). |
| `objectid` | The row's ID in the city's data service. Unique. |
| `received_at` | Date and time the request was received, in Eastern clock time. The city stores Eastern time as if it were UTC; it is used as stored. |
| `date` | The day received. Joins to `dates`. |
| `request_type_id` | Joins to `request_types`. |
| `place_id` | Joins to `places`. |
| `staff_reported` | True when the city marked the request as observed by its own staff in the field, rather than reported by a resident. |
| `fiscal_year_as_labelled` | The fiscal year as the city labelled it. Use `dates[fiscal_year]` for analysis; this column is for checking. |

## request_types.parquet

| Column | Meaning |
|---|---|
| `request_type_id` | Key. |
| `department` | City department that owns the request, as recorded. |
| `division` | Division within the department, as recorded (sometimes blank). |
| `request_type` | The city's request type code. |
| `type_group` | A plain-language group made for this project. "(likely)" marks a meaning read from the data, not confirmed by the city. |
| `is_missed_collection` | True for the missed garbage, recycling, yard waste, bulky item and business garbage types. |

## places.parquet

| Column | Meaning |
|---|---|
| `place_id` | Key. |
| `council_district` | City council district, as recorded. Blank for some rows. |
| `neighborhood_area` | The city's Neighborhood Profile Area number. |
| `cmpd_division` | Police patrol division. |
| `zip_code` | Five-digit ZIP code. Where the city's record had a mistyped ZIP (outside 28000 to 28299, or cut short) and the same county parcel or street address appears elsewhere with one Charlotte-area ZIP, that ZIP is used. Other mistyped ZIPs are left as entered. |
| `street` | Street name with direction and type, such as "S MINT ST". Blank for sensitive request types. |
| `street_block` | Hundred-block, such as "1700 block of S MINT ST". Blank for sensitive request types and where the house number is missing. |

## dates.parquet

One row per day from the first request to the last.

| Column | Meaning |
|---|---|
| `date` | Key. |
| `calendar_year`, `calendar_month`, `month_name` | Calendar parts. |
| `fiscal_year` | Charlotte's fiscal year runs July to June: July 2025 is fiscal 2026. |
| `fiscal_month_no` | 1 = July ... 12 = June. Sort month names by this. |
| `fiscal_year_label` | Such as "FY2026". |
| `week_starting_monday` | The Monday that starts the week. |
| `weekday_no`, `weekday` | 1 = Monday ... 7 = Sunday. |
| `is_weekend` | Saturday or Sunday. |

## missed_street_blocks.parquet

One row per street block per fiscal year that had at least one missed-collection report.

| Column | Meaning |
|---|---|
| `fiscal_year` | Fiscal year of the misses. |
| `street_block`, `street`, `zip_code`, `council_district` | Where. The ZIP is corrected as in `places`. |
| `incidents` | Missed-collection incidents. One incident is one address, one service, one week: two reports about the same missed garbage pickup in the same week count once. |
| `reports` | Missed-collection reports as people made them. |
| `weeks_with_a_miss` | Separate weeks with at least one miss on the block. |
| `addresses_reporting` | Addresses on the block that reported a miss. |
| `repeat_addresses` | Addresses on the block with 3 or more incidents in the year. |
| `most_addresses_in_one_week` | The most addresses on the block that reported the same service missed in the same week. A high number suggests a skipped street rather than one household's problem. |
| `services` | Which services were reported missed. |
| `is_repeat_block` | True when the block had misses on 3 or more separate weeks. |
| `rank_in_city`, `rank_in_district` | Rank by incidents within the year (1 = most). |

## Things to keep in mind

- **A report is not a confirmed miss.** Places that call 311 more will look worse without being served worse.
- **The data shows demand, not performance.** There is no close date or status, so it cannot show response times or open backlog.
- **The current fiscal year is partial.** Compare full years, or the same months across years.
