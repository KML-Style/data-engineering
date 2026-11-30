WITH dates AS (
    SELECT DISTINCT match_day AS full_date FROM {{ ref('stg_fixtures') }} WHERE match_day IS NOT NULL
    UNION
    SELECT DISTINCT upload_date AS full_date FROM {{ ref('stg_videos') }} WHERE upload_date IS NOT NULL
)
SELECT
    TO_CHAR(full_date, 'YYYYMMDD')::BIGINT AS id,
    EXTRACT(DAY FROM full_date)::INT AS day,
    EXTRACT(MONTH FROM full_date)::INT AS month,
    EXTRACT(YEAR FROM full_date)::INT AS year
FROM dates