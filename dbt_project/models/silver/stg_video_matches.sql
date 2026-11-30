SELECT DISTINCT
    video_id,
    fixture_id,
    COALESCE(query_kind, 'post') AS interview_type,
    COALESCE(link_confidence, 'medium') AS link_confidence,
    batch_date,
    ingested_at
FROM {{ source('bronze', 'youtube_video_matches') }}
WHERE video_id IS NOT NULL
  AND fixture_id IS NOT NULL
