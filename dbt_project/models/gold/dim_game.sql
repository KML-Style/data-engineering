SELECT
    fixture_id::BIGINT AS id,
    result_label::VARCHAR(50) AS result,
    round::VARCHAR(100) AS avancement,
    stakes::VARCHAR(100) AS stakes
FROM {{ ref('stg_fixtures') }}