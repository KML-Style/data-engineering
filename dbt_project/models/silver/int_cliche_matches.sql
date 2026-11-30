WITH videos AS (
    SELECT video_id, LOWER(full_text) AS text_lower
    FROM {{ ref('stg_videos') }}
),
cliches AS (
    SELECT id as cliche_id, expression, word_count
    FROM {{ ref('dim_cliche') }}
)
SELECT
    v.video_id,
    c.cliche_id,
    c.expression,
    c.word_count,
    regexp_count(v.text_lower, c.expression) AS occurrences
FROM videos v
CROSS JOIN cliches c
WHERE regexp_count(v.text_lower, c.expression) > 0