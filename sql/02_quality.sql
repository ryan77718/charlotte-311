-- 02  Data quality checks. Each table answers one plain question.

-- How many rows, and how many look wrong in obvious ways?
CREATE OR REPLACE TABLE qc_summary AS
SELECT
    count(*)                                                              AS rows,
    count(DISTINCT objectid)                                              AS distinct_objectids,
    count(DISTINCT request_no)                                            AS distinct_request_numbers,
    count(*) FILTER (WHERE request_no IS NULL)                            AS missing_request_number,
    count(*) FILTER (WHERE received_at IS NULL)                           AS missing_received_time,
    count(*) FILTER (WHERE received_at < TIMESTAMP '2016-07-01')          AS received_before_fy2017,
    count(*) FILTER (WHERE received_date > getvariable('pull_date'))      AS received_after_pull_date,
    count(*) FILTER (WHERE fiscal_year <> fiscal_year_from_date)          AS fiscal_year_disagrees_with_date,
    count(*) FILTER (WHERE department IS NULL)                            AS missing_department,
    count(*) FILTER (WHERE request_type IS NULL)                          AS missing_request_type,
    count(*) FILTER (WHERE council_district IS NULL)                      AS missing_council_district,
    count(*) FILTER (WHERE full_address IS NULL)                          AS missing_address,
    count(*) FILTER (WHERE house_number IS NULL)                          AS missing_house_number,
    count(*) FILTER (WHERE house_number_implausible)                      AS implausible_house_number,
    count(*) FILTER (WHERE city IS DISTINCT FROM 'CHARLOTTE')             AS outside_charlotte_or_blank_city,
    count(*) FILTER (WHERE latitude IS NULL OR latitude = 0)              AS missing_coordinates,
    count(*) FILTER (WHERE staff_reported)                                AS staff_reported
FROM requests;

-- Requests per fiscal year, as the city labels it and as the date implies.
CREATE OR REPLACE TABLE qc_fiscal_years AS
SELECT
    fiscal_year,
    count(*)                                                AS requests,
    count(*) FILTER (WHERE fiscal_year <> fiscal_year_from_date) AS label_disagrees_with_date,
    min(received_at)                                        AS earliest,
    max(received_at)                                        AS latest
FROM requests
GROUP BY ALL
ORDER BY fiscal_year;

-- Rows whose received date is after the day the data was pulled.
CREATE OR REPLACE TABLE qc_future_dates AS
SELECT objectid, request_no, received_at, fiscal_year, department, request_type
FROM requests
WHERE received_date > getvariable('pull_date')
ORDER BY received_at;

-- Request numbers that appear on more than one row.
CREATE OR REPLACE TABLE qc_duplicate_request_numbers AS
SELECT
    request_no,
    count(*)                         AS copies,
    count(DISTINCT request_type)     AS different_types,
    count(DISTINCT received_at)      AS different_times,
    count(DISTINCT full_address)     AS different_addresses,
    min(fiscal_year_from_date)       AS first_fiscal_year
FROM requests
WHERE request_no IS NOT NULL
GROUP BY request_no
HAVING count(*) > 1;

-- Blank values in each field of the original download.
CREATE OR REPLACE TABLE qc_blanks AS
UNPIVOT (
    SELECT sum(CASE WHEN nullif(trim(CAST(COLUMNS(*) AS VARCHAR)), '') IS NULL THEN 1 ELSE 0 END)
    FROM raw
) ON COLUMNS(*) INTO NAME field VALUE blank_rows;

-- When does each request type first and last appear? Types that start late
-- or stop early are often renamed, not new or discontinued.
CREATE OR REPLACE TABLE qc_type_lifespans AS
SELECT
    department,
    request_type,
    sum(requests)               AS requests,
    min(first_fiscal_year)      AS first_fiscal_year,
    max(last_fiscal_year)       AS last_fiscal_year
FROM request_types
GROUP BY ALL;

-- Missing council district, by department and year.
CREATE OR REPLACE TABLE qc_missing_district AS
SELECT
    fiscal_year_from_date                                   AS fiscal_year,
    department,
    count(*)                                                AS requests,
    count(*) FILTER (WHERE council_district IS NULL)        AS missing_district
FROM requests
GROUP BY ALL;

-- ZIP codes outside the Charlotte area or cut short, and what was done.
CREATE OR REPLACE TABLE qc_zip_fixes AS
SELECT
    count(*) FILTER (WHERE zip_looks_wrong)                                  AS zip_looks_wrong,
    count(*) FILTER (WHERE zip_fixed_from = 'parcel')                        AS fixed_from_parcel,
    count(*) FILTER (WHERE zip_fixed_from = 'street address')                AS fixed_from_street_address,
    count(*) FILTER (WHERE zip_looks_wrong AND zip_fixed_from IS NULL)       AS left_as_entered,
    count(*) FILTER (WHERE zip_fixed_from IS NOT NULL
                       AND address_key IS DISTINCT FROM full_address)        AS address_key_updated
FROM requests;

-- The most common corrections, ZIP to ZIP (no addresses).
CREATE OR REPLACE TABLE qc_zip_fix_examples AS
SELECT zip_code_as_entered, zip_code, count(*) AS requests
FROM requests
WHERE zip_fixed_from IS NOT NULL
GROUP BY ALL
ORDER BY requests DESC, zip_code_as_entered;

-- Town or city on the address, as recorded.
CREATE OR REPLACE TABLE qc_city_values AS
SELECT city, count(*) AS requests, count(*) FILTER (WHERE council_district IS NULL) AS no_council_district
FROM requests
GROUP BY ALL
ORDER BY requests DESC;

-- Council district values as recorded.
CREATE OR REPLACE TABLE qc_district_values AS
SELECT council_district, count(*) AS requests
FROM requests
GROUP BY ALL
ORDER BY council_district;

-- The time check behind the "Eastern time stored as UTC" reading:
-- weekday requests by hour as stored.
CREATE OR REPLACE TABLE qc_hour_of_day AS
SELECT hour(received_at) AS hour_as_stored, count(*) AS requests
FROM requests
WHERE isodow(received_at) <= 5
GROUP BY ALL
ORDER BY hour_as_stored;

-- Clock times that are suspiciously common (batch-created records).
CREATE OR REPLACE TABLE qc_common_clock_times AS
SELECT strftime(received_at, '%H:%M:%S') AS clock_time, request_type, count(*) AS requests
FROM requests
GROUP BY ALL
ORDER BY requests DESC
LIMIT 15;
