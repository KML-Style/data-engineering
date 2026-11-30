SELECT
    f.id AS declaration_id,
    c.cliche_id::BIGINT AS cliche_id,
    c.occurrences::INT AS occurrences
FROM {{ ref('fact_declaration') }} AS f
JOIN {{ ref('int_cliche_matches') }} AS c USING (video_id)