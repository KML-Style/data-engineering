WITH channels AS (
    SELECT
        COALESCE(channel_id, 'unknown:' || channel_name) AS channel_key,
        channel_name
    FROM {{ ref('stg_videos') }}
)
SELECT
    ABS(HASHTEXTEXTENDED(channel_key, 0))::BIGINT AS id,
    max(channel_name)::VARCHAR(150) AS name,
    'YouTube'::VARCHAR(50) AS type
FROM channels
GROUP BY channel_key