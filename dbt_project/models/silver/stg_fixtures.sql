SELECT DISTINCT
    fixture_id,
    match_date,
    CAST(match_date AS DATE) AS match_day,
    league_id,
    league_name,
    COALESCE(league_country, 'International') AS league_country,
    season,
    round,
    status_short,
    home_team_id,
    home_team_name,
    away_team_id,
    away_team_name,
    home_goals,
    away_goals,
    CASE
        WHEN home_goals IS NULL OR away_goals IS NULL THEN 'NOT_PLAYED'
        WHEN home_goals > away_goals THEN 'HOME_WIN'
        WHEN away_goals > home_goals THEN 'AWAY_WIN'
        ELSE 'DRAW'
    END AS result_label,
    CASE
        WHEN LOWER(round) LIKE '%final%' THEN 'High'
        WHEN league_id = 2 THEN 'High'
        ELSE 'Regular'
    END AS stakes
FROM {{ source('bronze', 'football_fixtures') }}
WHERE fixture_id IS NOT NULL