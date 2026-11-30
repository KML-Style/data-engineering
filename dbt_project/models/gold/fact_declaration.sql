{{ config(
    indexes=[
        {'columns': ['person_id']},
        {'columns': ['club_id']},
        {'columns': ['game_id']},
        {'columns': ['competition_id']},
        {'columns': ['media_id']},
        {'columns': ['date_id']}
    ]
) }}

WITH cliche_agg AS (
    SELECT
        video_id,
        SUM(occurrences * word_count)::INT AS cliches_words,
        COUNT(DISTINCT cliche_id)::INT AS distinct_cliche_expressions,
        SUM(occurrences)::INT AS total_expressions
    FROM {{ ref('int_cliche_matches') }}
    GROUP BY video_id
)
SELECT
    ABS(HASHTEXTEXTENDED(vm.video_id || ':' || vm.fixture_id::TEXT, 0))::BIGINT AS id,
    v.video_id,
    vm.fixture_id,
    v.total_words::INT AS total_words,
    COALESCE(c.cliches_words, 0)::INT AS cliches_words,
    COALESCE(c.distinct_cliche_expressions, 0)::INT AS distinct_cliche_expressions,
    COALESCE(c.total_expressions, 0)::INT AS total_expressions,
    ROUND(
        COALESCE(c.cliches_words, 0)::NUMERIC / GREATEST(v.total_words, 1),
        4
    )::DOUBLE PRECISION AS banality_index,
    v.interview_type::VARCHAR(50) AS type,

    -1::BIGINT AS person_id,
    f.home_team_id::BIGINT AS club_id,
    vm.fixture_id::BIGINT AS game_id,
    f.league_id::BIGINT AS competition_id,
    m.id::BIGINT AS media_id,
    TO_CHAR(COALESCE(v.upload_date, f.match_day), 'YYYYMMDD')::BIGINT AS date_id,
    GREATEST(v.ingested_at, vm.ingested_at) AS ingested_at
FROM {{ ref('stg_video_matches') }} vm
JOIN {{ ref('stg_videos') }} v ON vm.video_id = v.video_id
JOIN {{ ref('stg_fixtures') }} f ON vm.fixture_id = f.fixture_id
LEFT JOIN {{ ref('dim_media') }} m
    ON m.id = ABS(
        HASHTEXTEXTENDED(COALESCE(v.channel_id, 'unknown:' || v.channel_name), 0)
    )::BIGINT
LEFT JOIN cliche_agg c ON v.video_id = c.video_id