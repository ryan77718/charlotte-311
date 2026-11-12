-- 04  District picture: what each council district asks 311 for, and how
-- that changes by year and season. Raw counts: there is no sourced
-- population figure per district here, so no per-person rates.

CREATE OR REPLACE TABLE requests_grouped AS
SELECT r.*, t.type_group
FROM requests r
JOIN request_types t
  ON  t.department   IS NOT DISTINCT FROM r.department
  AND t.division     IS NOT DISTINCT FROM r.division
  AND t.request_type IS NOT DISTINCT FROM r.request_type;

-- Requests per district, per fiscal year, with change on the prior year.
CREATE OR REPLACE TABLE district_trend AS
WITH counts AS (
    SELECT council_district, fiscal_year_from_date AS fiscal_year, count(*) AS requests
    FROM requests
    GROUP BY ALL
)
SELECT
    *,
    requests - lag(requests) OVER (PARTITION BY council_district ORDER BY fiscal_year) AS change_on_prior_year,
    round(requests / lag(requests) OVER (PARTITION BY council_district ORDER BY fiscal_year) - 1, 4) AS pct_change_on_prior_year
FROM counts;

-- Requests per district, per fiscal year, per plain-language group.
CREATE OR REPLACE TABLE district_groups AS
SELECT council_district, fiscal_year_from_date AS fiscal_year, type_group, count(*) AS requests
FROM requests_grouped
GROUP BY ALL;

-- Requests per district, per fiscal year, per department.
CREATE OR REPLACE TABLE district_departments AS
SELECT council_district, fiscal_year_from_date AS fiscal_year, department, count(*) AS requests
FROM requests
GROUP BY ALL;

-- Top 10 request types in each district, per fiscal year.
CREATE OR REPLACE TABLE district_top_types AS
WITH counts AS (
    SELECT council_district, fiscal_year_from_date AS fiscal_year, request_type, type_group, count(*) AS requests
    FROM requests_grouped
    GROUP BY ALL
),
ranked AS (
    SELECT
        *,
        rank() OVER (PARTITION BY council_district, fiscal_year ORDER BY requests DESC) AS rank_in_district,
        round(requests / sum(requests) OVER (PARTITION BY council_district, fiscal_year), 4) AS share_of_district
    FROM counts
)
SELECT * FROM ranked WHERE rank_in_district <= 10;

-- Seasonality: requests per calendar month, per district and group.
CREATE OR REPLACE TABLE district_months AS
SELECT
    council_district,
    fiscal_year_from_date             AS fiscal_year,
    month(received_at)                AS calendar_month,
    strftime(received_at, '%b')       AS month_name,
    type_group,
    count(*)                          AS requests
FROM requests_grouped
GROUP BY ALL;
