-- 05  Tables for Power BI: one fact table and three lookup tables (a star).
--
-- PRIVACY. No house numbers, full addresses, coordinates or free-text titles.
-- The smallest place shown is a street hundred-block, and for housing,
-- neighborhood-code and police requests not even that: district and
-- neighborhood only.

CREATE OR REPLACE TABLE pbi_request_type AS
SELECT
    row_number() OVER (ORDER BY department, division, request_type) AS request_type_id,
    department,
    division,
    request_type,
    type_group,
    is_missed_collection
FROM request_types;

CREATE OR REPLACE TABLE pbi_requests_placed AS
SELECT
    r.*,
    r.department IN ('Housing and NBHD Serv', 'Police') AS is_sensitive_type,
    CASE WHEN r.department IN ('Housing and NBHD Serv', 'Police') THEN NULL ELSE r.street END       AS shown_street,
    CASE WHEN r.department IN ('Housing and NBHD Serv', 'Police') THEN NULL ELSE r.street_block END AS shown_street_block
FROM requests r;

CREATE OR REPLACE TABLE pbi_place AS
SELECT
    row_number() OVER (ORDER BY council_district, neighborhood_area, zip_code, shown_street, shown_street_block) AS place_id,
    council_district,
    neighborhood_area,
    cmpd_division,
    zip_code,
    shown_street        AS street,
    shown_street_block  AS street_block
FROM (
    SELECT DISTINCT council_district, neighborhood_area, cmpd_division, zip_code, shown_street, shown_street_block
    FROM pbi_requests_placed
);

CREATE OR REPLACE TABLE pbi_date AS
SELECT
    CAST(d AS DATE)                                                       AS date,
    year(d)                                                               AS calendar_year,
    month(d)                                                              AS calendar_month,
    strftime(d, '%b')                                                     AS month_name,
    year(d) + CASE WHEN month(d) >= 7 THEN 1 ELSE 0 END                   AS fiscal_year,
    ((month(d) + 5) % 12) + 1                                             AS fiscal_month_no,   -- July = 1
    'FY' || (year(d) + CASE WHEN month(d) >= 7 THEN 1 ELSE 0 END)         AS fiscal_year_label,
    CAST(date_trunc('week', d) AS DATE)                                   AS week_starting_monday,
    isodow(d)                                                             AS weekday_no,        -- 1 = Monday
    dayname(d)                                                            AS weekday,
    isodow(d) >= 6                                                        AS is_weekend
FROM range(
    (SELECT CAST(min(received_date) AS TIMESTAMP) FROM requests),
    (SELECT CAST(max(received_date) AS TIMESTAMP) FROM requests) + INTERVAL 1 DAY,
    INTERVAL 1 DAY
) AS t(d);

CREATE OR REPLACE TABLE pbi_requests AS
SELECT
    r.request_no,
    r.objectid,
    r.received_at,
    r.received_date                   AS date,
    t.request_type_id,
    p.place_id,
    r.staff_reported,
    r.fiscal_year                     AS fiscal_year_as_labelled
FROM pbi_requests_placed r
JOIN pbi_request_type t
  ON  t.department   IS NOT DISTINCT FROM r.department
  AND t.division     IS NOT DISTINCT FROM r.division
  AND t.request_type IS NOT DISTINCT FROM r.request_type
JOIN pbi_place p
  ON  p.council_district  IS NOT DISTINCT FROM r.council_district
  AND p.neighborhood_area IS NOT DISTINCT FROM r.neighborhood_area
  AND p.cmpd_division     IS NOT DISTINCT FROM r.cmpd_division
  AND p.zip_code          IS NOT DISTINCT FROM r.zip_code
  AND p.street            IS NOT DISTINCT FROM r.shown_street
  AND p.street_block      IS NOT DISTINCT FROM r.shown_street_block;

-- Street blocks with repeat misses, ready to join to the place table by name.
CREATE OR REPLACE TABLE pbi_missed_street_blocks AS
SELECT fiscal_year, street_block, street, zip_code, council_district, incidents, reports,
       weeks_with_a_miss, addresses_reporting, repeat_addresses, most_addresses_in_one_week, services,
       is_repeat_block, rank_in_city, rank_in_district
FROM missed_by_block_fy;

-- Snappy compression: the format every Parquet reader handles, Power BI included.
COPY pbi_requests             TO 'powerbi/requests.parquet'             (FORMAT parquet, COMPRESSION snappy);
COPY pbi_request_type         TO 'powerbi/request_types.parquet'        (FORMAT parquet, COMPRESSION snappy);
COPY pbi_place                TO 'powerbi/places.parquet'               (FORMAT parquet, COMPRESSION snappy);
COPY pbi_date                 TO 'powerbi/dates.parquet'                (FORMAT parquet, COMPRESSION snappy);
COPY pbi_missed_street_blocks TO 'powerbi/missed_street_blocks.parquet' (FORMAT parquet, COMPRESSION snappy);
