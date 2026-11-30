SELECT
    cliche_id::BIGINT AS id,
    cliche_id::BIGINT AS cliche_id,
    expression::VARCHAR(500) AS expression,
    language::VARCHAR(10) AS language,
    word_count::INT AS word_count
FROM {{ ref('stg_cliches') }}