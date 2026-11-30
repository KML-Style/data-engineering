WITH clubs AS (
    SELECT
        home_team_id::BIGINT AS id,
        home_team_name::VARCHAR(150) AS name,
        league_country::VARCHAR(100) AS country,
        league_name::VARCHAR(150) AS league
    FROM {{ ref('stg_fixtures') }}
    UNION
    SELECT
        away_team_id::BIGINT AS id,
        away_team_name::VARCHAR(150) AS name,
        league_country::VARCHAR(100) AS country,
        league_name::VARCHAR(150) AS league
    FROM {{ ref('stg_fixtures') }}
)
SELECT DISTINCT ON (id)
    id,
    name,
    country,
    league
FROM clubs
WHERE id IS NOT NULL
ORDER BY id, name