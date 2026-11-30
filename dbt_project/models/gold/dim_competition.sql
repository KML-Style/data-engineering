SELECT DISTINCT
    league_id::BIGINT AS id,
    league_name::VARCHAR(150) AS name,
    CASE WHEN league_id = 2 THEN 10 ELSE 7 END AS prestige,
    league_country::VARCHAR(100) AS scope,
    CASE WHEN league_id = 2 THEN 'Cup' ELSE 'League' END::VARCHAR(100) AS format
FROM {{ ref('stg_fixtures') }}
WHERE league_id IS NOT NULL