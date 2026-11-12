-- 01  Turn the raw download into one tidy table of requests.
--
-- TIMES. The city's RECEIVED_DATE is Eastern clock time stored as if it were
-- UTC: read as stored, requests peak 8 a.m. to 4 p.m. and almost none arrive
-- between 1 and 6 a.m. So it is read as-is, with no time-zone shift.
--
-- PRIVACY. This table keeps full addresses for local work. Anything meant to
-- be seen by others is built later at street-block level at most.

-- A view, not a copy: the raw pages are read straight from disk.
CREATE OR REPLACE VIEW raw AS
SELECT * FROM read_parquet('data/raw/page_*.parquet');

CREATE OR REPLACE TABLE requests_as_entered AS
WITH base AS (
    SELECT
        OBJECTID                                                    AS objectid,
        REQUEST_NO                                                  AS request_no,
        CAST(epoch_ms(RECEIVED_DATE) AS TIMESTAMP)                  AS received_at,
        FISCAL_YEAR                                                 AS fiscal_year,
        TRY_CAST(split_part(FISCAL_MONTH, '-', 1) AS INTEGER)       AS fiscal_month_no,
        nullif(trim(DEPARTMENT), '')                                AS department,
        nullif(trim(DIVISION), '')                                  AS division,
        nullif(trim(REQUEST_TYPE), '')                              AS request_type,
        coalesce(INTERNAL_FIELD_OBSERVATION = 'Y', false)           AS staff_reported,
        nullif(trim(COUNCIL_DISTRICT), '')                          AS council_district,
        nullif(trim(NEIGHBORHOOD_PROFILE_AREA), '')                 AS neighborhood_area,
        nullif(trim(CMPD_DIVISION), '')                             AS cmpd_division,
        nullif(left(trim(ZIP_CODE), 5), '')                         AS zip_code_as_entered,
        -- BLOCK_NO is the house number. Numbers above 99,999 (such as
        -- 8,742,212) are typos and are treated as missing.
        CASE WHEN TRY_CAST(trim(BLOCK_NO) AS INTEGER) BETWEEN 1 AND 99999
             THEN TRY_CAST(trim(BLOCK_NO) AS INTEGER) END           AS house_number,
        TRY_CAST(trim(BLOCK_NO) AS BIGINT) > 99999                  AS house_number_implausible,
        nullif(upper(trim(CITY)), '')                               AS city,
        nullif(trim(concat_ws(' ',
            nullif(trim(STREET_DIRECTION), ''),
            nullif(trim(STREET_NAME), ''),
            nullif(trim(STREET_TYPE), ''))), '')                    AS street,
        nullif(trim(PID), '')                                       AS parcel_id,
        nullif(upper(trim(FULL_ADDRESS)), '')                       AS full_address,
        LATITUDE                                                    AS latitude,
        LONGITUDE                                                   AS longitude
    FROM raw
)
SELECT
    *,
    -- Charlotte-area ZIP codes run 28000 to 28299. Anything else, such as
    -- 29209 (South Carolina) or a ZIP cut short to 282, is a typo.
    coalesce(NOT regexp_matches(zip_code_as_entered, '^28[0-2][0-9]{2}$'), false)
                                                                    AS zip_looks_wrong
FROM base;

-- ZIP CODES. A mistyped ZIP is replaced only when the data itself shows the
-- right one: the same county parcel, or failing that the same street address
-- in the same council district, appears elsewhere with exactly one
-- Charlotte-area ZIP. The rest are left as entered. The original is kept in
-- zip_code_as_entered, and zip_fixed_from says which evidence was used.
CREATE OR REPLACE TABLE requests AS
WITH parcel_zip AS (
    SELECT parcel_id, any_value(zip_code_as_entered) AS zip
    FROM requests_as_entered
    WHERE parcel_id IS NOT NULL AND zip_code_as_entered IS NOT NULL AND NOT zip_looks_wrong
    GROUP BY parcel_id
    HAVING count(DISTINCT zip_code_as_entered) = 1
),
address_zip AS (
    SELECT street, house_number, council_district, any_value(zip_code_as_entered) AS zip
    FROM requests_as_entered
    WHERE street IS NOT NULL AND house_number IS NOT NULL AND council_district IS NOT NULL
      AND zip_code_as_entered IS NOT NULL AND NOT zip_looks_wrong
    GROUP BY street, house_number, council_district
    HAVING count(DISTINCT zip_code_as_entered) = 1
),
base AS (
    SELECT
        r.*,
        CASE WHEN p.zip IS NOT NULL THEN 'parcel'
             WHEN a.zip IS NOT NULL THEN 'street address' END       AS zip_fixed_from,
        coalesce(p.zip, a.zip, r.zip_code_as_entered)               AS zip_code
    FROM requests_as_entered r
    LEFT JOIN parcel_zip p
           ON r.zip_looks_wrong AND p.parcel_id = r.parcel_id
    LEFT JOIN address_zip a
           ON r.zip_looks_wrong AND a.street = r.street AND a.house_number = r.house_number
          AND a.council_district = r.council_district
)
SELECT
    *,
    CAST(received_at AS DATE)                                       AS received_date,
    -- Charlotte's fiscal year runs July to June: July 2025 is fiscal 2026.
    year(received_at) + CASE WHEN month(received_at) >= 7 THEN 1 ELSE 0 END
                                                                    AS fiscal_year_from_date,
    CAST(date_trunc('week', received_at) AS DATE)                   AS received_week,      -- Monday
    dayname(received_at)                                            AS received_weekday,
    isodow(received_at)                                             AS received_weekday_no, -- 1 = Monday
    (house_number // 100) * 100                                     AS hundred_block,
    -- "3200 block of LIBETH ST"; house numbers 1 to 99 are the "1-99 block".
    CASE WHEN house_number IS NOT NULL AND street IS NOT NULL
         THEN CASE WHEN house_number < 100 THEN '1-99' ELSE CAST((house_number // 100) * 100 AS VARCHAR) END
              || ' block of ' || street
    END                                                             AS street_block,
    -- The same street name can exist in more than one part of town, so the
    -- block key carries the ZIP code.
    CASE WHEN house_number IS NOT NULL AND street IS NOT NULL
         THEN CASE WHEN house_number < 100 THEN '1-99' ELSE CAST((house_number // 100) * 100 AS VARCHAR) END
              || ' block of ' || street || ' (' || coalesce(zip_code, '?') || ')'
    END                                                             AS street_block_key,
    -- One address = the full street address as the city recorded it, with
    -- the ZIP at its end swapped for the corrected one where it was fixed.
    CASE WHEN zip_fixed_from IS NOT NULL AND ends_with(full_address, zip_code_as_entered)
         THEN left(full_address, length(full_address) - length(zip_code_as_entered)) || zip_code
         ELSE full_address
    END                                                             AS address_key
FROM base;

DROP TABLE requests_as_entered;

-- One row per request type, with a plain-language group.
-- "Likely" marks a meaning read from the data that the city has not confirmed.
CREATE OR REPLACE TABLE request_types AS
SELECT
    department,
    division,
    request_type,
    count(*)                                              AS requests,
    min(fiscal_year_from_date)                            AS first_fiscal_year,
    max(fiscal_year_from_date)                            AS last_fiscal_year,
    request_type LIKE 'MISSED%'                           AS is_missed_collection,
    CASE
        WHEN request_type LIKE 'MISSED%'                                   THEN 'Missed collection'
        WHEN request_type IN ('NON_RECYCLABLE ITEMS', 'RECYCLABLE ITEMS')  THEN 'Bulky item pickup (likely)'
        WHEN request_type LIKE 'CART%'                                     THEN 'Garbage and recycling carts'
        WHEN request_type LIKE 'SW DOCUMENT%'                              THEN 'Collection notes (likely crew-entered)'
        -- Filed under Housing and NBHD Serv / 311 Partner Liaison, but these
        -- are residents asking 311 for documents, not code complaints.
        WHEN request_type LIKE '311%'                                      THEN '311 documents and information'
        WHEN department = 'Solid Waste Services'                           THEN 'Other trash and recycling'
        WHEN department = 'Housing and NBHD Serv'                          THEN 'Housing and neighborhood code'
        WHEN department IN ('Transportation', 'NCDOT')                     THEN 'Streets, signs and lights'
        WHEN department = 'UT-Utilities'                                   THEN 'Water and sewer'
        WHEN department = 'Storm Water Services'                           THEN 'Storm water and drainage'
        WHEN department = 'Eng & Prop Mgmt/City'                           THEN 'Trees, landscaping and city property'
        WHEN department = 'Police'                                         THEN 'Police (non-emergency)'
        ELSE 'Other city services'
    END                                                   AS type_group
FROM requests
GROUP BY ALL;
