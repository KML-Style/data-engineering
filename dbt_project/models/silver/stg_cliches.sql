SELECT
    cliche_id,
    trim(expression) AS expression,
    lower(language) AS language,
    word_count
FROM {{ ref('cliche_lexicon') }}
WHERE cliche_id IS NOT NULL
  AND expression IS NOT NULL
  AND word_count > 0
