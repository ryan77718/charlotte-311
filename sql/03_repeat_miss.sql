-- 03  Repeat-miss finder.
--
-- A REPORT is one 311 request saying a collection was missed.
-- An INCIDENT is one address + one service + one week: if a resident reports
-- the same missed garbage pickup twice that week, that is one incident.
-- Reports are what people told 311. They are not confirmed misses: places
-- that call more will look worse without being served worse.

CREATE OR REPLACE TABLE missed_reports AS
SELECT
    *,
    CASE request_type
        WHEN 'MISSED GARBAGE'           THEN 'Garbage'
        WHEN 'MISSED RECYCLING'         THEN 'Recycling'
        WHEN 'MISSED YARD WASTE'        THEN 'Yard waste'
        WHEN 'MISSED BULKY ITEM'        THEN 'Bulky item'
        WHEN 'MISSED BUSINESS GARBAGE'  THEN 'Business garbage'
        ELSE 'Other: ' || lower(replace(request_type, 'MISSED ', ''))
    END AS service
FROM requests
WHERE request_type LIKE 'MISSED%';

CREATE OR REPLACE TABLE missed_incidents AS
SELECT
    address_key,
    service,
    received_week,
    min(received_at)                         AS first_report_at,
    min(fiscal_year_from_date)               AS fiscal_year,
    count(*)                                 AS reports,
    bool_or(staff_reported)                  AS any_staff_reported,
    any_value(street_block_key)              AS street_block_key,
    any_value(street_block)                  AS street_block,
    any_value(street)                        AS street,
    any_value(zip_code)                      AS zip_code,
    any_value(council_district)              AS council_district,
    any_value(neighborhood_area)             AS neighborhood_area
FROM missed_reports
WHERE address_key IS NOT NULL
GROUP BY address_key, service, received_week;

-- For every incident: how many incidents the same address had in the
-- 12 months up to and including it ("any 12 months" rule).
CREATE OR REPLACE TABLE missed_incidents_rolling AS
SELECT
    *,
    count(*) OVER (
        PARTITION BY address_key
        ORDER BY received_week
        RANGE BETWEEN INTERVAL 364 DAYS PRECEDING AND CURRENT ROW
    ) AS incidents_in_prior_12_months
FROM missed_incidents;

-- Addresses, per fiscal year. Repeat-miss address = 3 or more incidents in
-- the fiscal year. ADDRESS-LEVEL: stays on this computer.
CREATE OR REPLACE TABLE missed_by_address_fy AS
SELECT
    fiscal_year,
    address_key,
    any_value(street_block_key)                       AS street_block_key,
    any_value(street_block)                           AS street_block,
    any_value(zip_code)                               AS zip_code,
    any_value(council_district)                       AS council_district,
    count(*)                                          AS incidents,
    sum(reports)                                      AS reports,
    count(DISTINCT received_week)                     AS weeks,
    string_agg(DISTINCT service, ', ' ORDER BY service) AS services,
    max(incidents_in_prior_12_months)                 AS most_in_any_12_months,
    count(*) >= 3                                     AS is_repeat_address
FROM missed_incidents_rolling
GROUP BY fiscal_year, address_key;

-- Street blocks, per fiscal year. Repeat-miss street block = misses on
-- 3 or more separate weeks in the fiscal year, at any of its addresses.
CREATE OR REPLACE TABLE missed_by_block_fy AS
WITH blocks AS (
    SELECT
        i.fiscal_year,
        i.street_block_key,
        any_value(i.street_block)                               AS street_block,
        any_value(i.street)                                     AS street,
        any_value(i.zip_code)                                   AS zip_code,
        mode(i.council_district)                                AS council_district,
        count(*)                                                AS incidents,
        sum(i.reports)                                          AS reports,
        count(DISTINCT i.received_week)                         AS weeks_with_a_miss,
        count(DISTINCT i.address_key)                           AS addresses_reporting,
        string_agg(DISTINCT i.service, ', ' ORDER BY i.service) AS services
    FROM missed_incidents i
    WHERE i.street_block_key IS NOT NULL
    GROUP BY i.fiscal_year, i.street_block_key
),
repeat_addresses AS (
    SELECT fiscal_year, street_block_key, count(*) AS repeat_addresses
    FROM missed_by_address_fy
    WHERE is_repeat_address AND street_block_key IS NOT NULL
    GROUP BY ALL
),
-- Several neighbors reporting the same service in the same week looks like
-- a skipped street rather than one household's problem.
block_weeks AS (
    SELECT fiscal_year, street_block_key, service, received_week, count(*) AS addresses_that_week
    FROM missed_incidents
    WHERE street_block_key IS NOT NULL
    GROUP BY ALL
),
peaks AS (
    SELECT fiscal_year, street_block_key, max(addresses_that_week) AS most_addresses_in_one_week
    FROM block_weeks
    GROUP BY ALL
)
SELECT
    b.*,
    coalesce(r.repeat_addresses, 0)                                                AS repeat_addresses,
    p.most_addresses_in_one_week,
    b.weeks_with_a_miss >= 3                                                       AS is_repeat_block,
    rank() OVER (PARTITION BY b.fiscal_year ORDER BY b.incidents DESC, b.weeks_with_a_miss DESC) AS rank_in_city,
    rank() OVER (PARTITION BY b.fiscal_year, b.council_district
                 ORDER BY b.incidents DESC, b.weeks_with_a_miss DESC)              AS rank_in_district
FROM blocks b
LEFT JOIN repeat_addresses r USING (fiscal_year, street_block_key)
LEFT JOIN peaks p USING (fiscal_year, street_block_key);

-- Street-wide misses: a block, a service and a week with 3 or more
-- addresses reporting. What share of incidents came in such clusters?
CREATE OR REPLACE TABLE missed_clusters AS
WITH block_weeks AS (
    SELECT fiscal_year, street_block_key, service, received_week, count(*) AS addresses
    FROM missed_incidents
    WHERE street_block_key IS NOT NULL
    GROUP BY ALL
)
SELECT
    fiscal_year,
    count(*) FILTER (WHERE addresses >= 3)                              AS cluster_block_weeks,
    coalesce(sum(addresses) FILTER (WHERE addresses >= 3), 0)           AS incidents_in_clusters,
    sum(addresses)                                                      AS incidents_with_a_block,
    round(coalesce(sum(addresses) FILTER (WHERE addresses >= 3), 0) / sum(addresses), 4) AS share_in_clusters
FROM block_weeks
GROUP BY fiscal_year;

-- How concentrated are misses? Share of a year's incidents that come from
-- the top 1% (and top 5%) of street blocks and of addresses that had any miss.
CREATE OR REPLACE TABLE missed_concentration AS
WITH ranked_blocks AS (
    SELECT
        fiscal_year,
        incidents,
        row_number() OVER (PARTITION BY fiscal_year ORDER BY incidents DESC) AS position,
        count(*) OVER (PARTITION BY fiscal_year)                             AS units,
        sum(incidents) OVER (PARTITION BY fiscal_year)                       AS total_incidents
    FROM missed_by_block_fy
),
ranked_addresses AS (
    SELECT
        fiscal_year,
        incidents,
        row_number() OVER (PARTITION BY fiscal_year ORDER BY incidents DESC) AS position,
        count(*) OVER (PARTITION BY fiscal_year)                             AS units,
        sum(incidents) OVER (PARTITION BY fiscal_year)                       AS total_incidents
    FROM missed_by_address_fy
),
both_levels AS (
    SELECT 'street blocks' AS level, * FROM ranked_blocks
    UNION ALL
    SELECT 'addresses'     AS level, * FROM ranked_addresses
)
SELECT
    fiscal_year,
    level,
    any_value(units)                                                                AS units_with_a_miss,
    any_value(total_incidents)                                                      AS incidents,
    sum(incidents) FILTER (WHERE position <= ceil(units * 0.01))                    AS incidents_top_1pct,
    sum(incidents) FILTER (WHERE position <= ceil(units * 0.05))                    AS incidents_top_5pct,
    round(sum(incidents) FILTER (WHERE position <= ceil(units * 0.01)) / any_value(total_incidents), 4) AS share_top_1pct,
    round(sum(incidents) FILTER (WHERE position <= ceil(units * 0.05)) / any_value(total_incidents), 4) AS share_top_5pct,
    count(*) FILTER (WHERE incidents = 1)                                           AS units_with_one_incident
FROM both_levels
GROUP BY fiscal_year, level;

-- Trend: reports and incidents per year and service.
CREATE OR REPLACE TABLE missed_trend AS
SELECT
    fiscal_year,
    service,
    count(*)                                  AS incidents,
    sum(reports)                              AS reports,
    count(*) FILTER (WHERE any_staff_reported) AS incidents_with_staff_report
FROM missed_incidents
GROUP BY ALL;

-- By council district, per year.
CREATE OR REPLACE TABLE missed_by_district_fy AS
WITH incidents AS (
    SELECT fiscal_year, council_district, count(*) AS incidents, sum(reports) AS reports
    FROM missed_incidents GROUP BY ALL
),
addresses AS (
    SELECT fiscal_year, council_district,
           count(*) AS addresses_with_a_miss,
           count(*) FILTER (WHERE is_repeat_address) AS repeat_addresses
    FROM missed_by_address_fy GROUP BY ALL
),
blocks AS (
    SELECT fiscal_year, council_district,
           count(*) AS blocks_with_a_miss,
           count(*) FILTER (WHERE is_repeat_block) AS repeat_blocks
    FROM missed_by_block_fy GROUP BY ALL
)
SELECT *
FROM incidents
LEFT JOIN addresses USING (fiscal_year, council_district)
LEFT JOIN blocks USING (fiscal_year, council_district);

-- When misses are reported: month of the fiscal year, and day of the week.
-- Day reported is not the collection day: a Monday report may be about Friday.
CREATE OR REPLACE TABLE missed_by_month AS
SELECT fiscal_year, month(first_report_at) AS calendar_month, strftime(first_report_at, '%b') AS month_name,
       service, count(*) AS incidents
FROM missed_incidents
GROUP BY ALL;

CREATE OR REPLACE TABLE missed_by_weekday AS
SELECT fiscal_year, isodow(first_report_at) AS weekday_no, dayname(first_report_at) AS weekday,
       count(*) AS incidents
FROM missed_incidents
GROUP BY ALL;
