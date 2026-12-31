WITH lexical AS (
    SELECT
        video_id,
        SUM(occurrences)::INT AS lexical_occurrences,
        COUNT(DISTINCT expression)::INT AS lexical_expressions
    FROM {{ ref('int_cliche_matches') }}
    GROUP BY video_id
),
lexicon AS (
    SELECT
        DISTINCT TRIM(REGEXP_REPLACE(
            LOWER(expression),
            '[[:space:][:punct:]]+',
            ' ',
            'g'
        )) AS normalized_expression
    FROM {{ ref('stg_cliches') }}
),
ai_mentions AS (
    SELECT
        int_ai.video_id,
        int_ai.expression,
        TRIM(REGEXP_REPLACE(
            LOWER(int_ai.expression),
            '[[:space:][:punct:]]+',
            ' ',
            'g'
        )) AS normalized_expression,
        lexicon.normalized_expression IS NULL AS is_novel
    FROM {{ ref('int_ai_cliche_matches') }} AS int_ai
    LEFT JOIN lexicon
        ON lexicon.normalized_expression = TRIM(REGEXP_REPLACE(
            LOWER(int_ai.expression),
            '[[:space:][:punct:]]+',
            ' ',
            'g'
        ))
),
ai AS (
    SELECT
        video_id,
        COUNT(*)::INT AS ai_occurrences,
        COUNT(DISTINCT expression)::INT AS ai_expressions,
        (COUNT(*) FILTER (WHERE is_novel))::INT AS ai_novel_occurrences,
        (COUNT(DISTINCT normalized_expression)
            FILTER (WHERE is_novel))::INT AS ai_novel_expressions
    FROM ai_mentions
    GROUP BY video_id
),
extractions AS (
    SELECT
        video_id,
        invalid_quote_count,
        model,
        extracted_at
    FROM {{ source('silver', 'ai_cliche_extractions') }}
),
video_ids AS (
    SELECT video_id FROM lexical
    UNION
    SELECT video_id FROM extractions
),
comparison AS (
    SELECT
        video_ids.video_id,
        COALESCE(lexical.lexical_occurrences, 0) AS lexical_occurrences,
        COALESCE(lexical.lexical_expressions, 0) AS lexical_expressions,
        COALESCE(ai.ai_occurrences, 0) AS ai_occurrences,
        COALESCE(ai.ai_expressions, 0) AS ai_expressions,
        COALESCE(ai.ai_occurrences, 0) AS valid_count,
        COALESCE(extractions.invalid_quote_count, 0) AS invalid_quote_count,
        COALESCE(ai.ai_novel_occurrences, 0) AS ai_novel_occurrences,
        COALESCE(ai.ai_novel_expressions, 0) AS ai_novel_expressions,
        extractions.model,
        extractions.extracted_at
    FROM video_ids
    LEFT JOIN lexical USING (video_id)
    LEFT JOIN ai USING (video_id)
    LEFT JOIN extractions USING (video_id)
)
SELECT
    video_id,
    lexical_occurrences,
    lexical_expressions,
    ai_occurrences,
    ai_expressions,
    valid_count,
    invalid_quote_count,
    CASE
        WHEN valid_count + invalid_quote_count > 0
        THEN valid_count::NUMERIC / (valid_count + invalid_quote_count)
    END AS verification_rate,
    ai_novel_occurrences,
    ai_novel_expressions,
    model,
    extracted_at
FROM comparison
