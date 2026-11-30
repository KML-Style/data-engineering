SELECT DISTINCT
    video_id,
    fixture_id,
    COALESCE(query_kind, 'post') AS interview_type,
    COALESCE(link_confidence, 'medium') AS link_confidence,
    title,
    COALESCE(channel, 'Unknown Channel') AS channel_name,
    channel_id,
    upload_date,
    duration_seconds,
    COALESCE(view_count, 0) AS view_count,
    COALESCE(language, 'unknown') AS language,
    full_text,
    GREATEST(array_length(regexp_split_to_array(trim(full_text), '\s+'), 1), 1) AS total_words,
    ingested_at
FROM {{ source('bronze', 'youtube_videos') }}
WHERE video_id IS NOT NULL
  AND full_text IS NOT NULL
  AND trim(full_text) <> ''