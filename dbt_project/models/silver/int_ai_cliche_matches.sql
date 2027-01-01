SELECT
    extraction.video_id,
    mention.value ->> 'expression' AS expression,
    mention.value ->> 'quote' AS quote,
    (mention.value ->> 'start_char')::INT AS start_char,
    (mention.value ->> 'end_char')::INT AS end_char,
    extraction.model,
    extraction.extracted_at
FROM {{ source('silver', 'ai_cliche_extractions') }} AS extraction
CROSS JOIN LATERAL jsonb_array_elements(extraction.cliches) AS mention(value)
