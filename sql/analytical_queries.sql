\set threshold 0.01

-- 1. Which players and coaches use clichéd expressions most often?
SELECT
    p.id, p.firstname, p.name,
    COUNT(*) AS nb_declarations,
    SUM(CASE WHEN f.banality_index >= :threshold THEN 1 ELSE 0 END) AS nb_banal_declarations,
    ROUND(AVG(CASE WHEN f.banality_index >= :threshold THEN 1.0 ELSE 0.0 END), 4) AS ratio
FROM gold.dim_person p
JOIN gold.fact_declaration f ON p.id = f.person_id
GROUP BY p.id, p.firstname, p.name
ORDER BY ratio DESC;

-- 1b. Only the coaches
SELECT
    p.id, p.firstname, p.name,
    COUNT(*) AS nb_declarations,
    SUM(CASE WHEN f.banality_index >= :threshold THEN 1 ELSE 0 END) AS nb_banal_declarations,
    ROUND(AVG(CASE WHEN f.banality_index >= :threshold THEN 1.0 ELSE 0.0 END), 4) AS ratio
FROM gold.dim_person p
JOIN gold.fact_declaration f ON p.id = f.person_id
WHERE LOWER(p.position) = 'coach'
GROUP BY p.id, p.firstname, p.name
ORDER BY ratio DESC;

-- 2. What are the five most used banal expressions?
SELECT
    c.id, c.expression,
    SUM(dc.occurrences) AS occurrence
FROM gold.dim_cliche c
JOIN gold.association_declaration_cliche dc ON c.id = dc.cliche_id
JOIN gold.fact_declaration f ON f.id = dc.declaration_id
GROUP BY c.id, c.expression
ORDER BY occurrence DESC
LIMIT 5;

-- 3a. Is the result of the game influencing the banality index?
SELECT
    g.result,
    ROUND(AVG(f.banality_index)::NUMERIC, 4) AS avg_banality_index,
    COUNT(*) AS nb_declarations
FROM gold.dim_game g
JOIN gold.fact_declaration f ON g.id = f.game_id
GROUP BY g.result;

-- 3b. Is the type of interview influencing the banality index?
SELECT
    type,
    ROUND(AVG(banality_index)::NUMERIC, 4) AS avg_banality_index,
    COUNT(*) AS nb_declarations
FROM gold.fact_declaration
GROUP BY type;

-- 3c. Is the stake of a match influencing the banality index?
SELECT
    g.stakes,
    ROUND(AVG(f.banality_index)::NUMERIC, 4) AS avg_banality_index,
    COUNT(*) AS nb_declarations
FROM gold.dim_game g
JOIN gold.fact_declaration f ON g.id = f.game_id
GROUP BY g.stakes;

-- 4. What clubs are producing the most banal interviews?
SELECT
    c.id, c.name,
    COUNT(*) AS nb_declarations,
    ROUND(AVG(f.banality_index)::NUMERIC, 4) AS avg_banality_index,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY f.banality_index) AS mdn_banality
FROM gold.dim_club c
JOIN gold.fact_declaration f ON c.id = f.club_id
GROUP BY c.id, c.name
HAVING COUNT(*) >= 1
ORDER BY mdn_banality DESC;

-- 5a. Are there medias producing more original interviews?
SELECT
    m.id, m.name,
    COUNT(*) AS nb_declarations,
    ROUND(AVG(f.banality_index)::NUMERIC, 4) AS avg_banality_index,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY f.banality_index) AS mdn_banality
FROM gold.dim_media m
JOIN gold.fact_declaration f ON m.id = f.media_id
GROUP BY m.id, m.name
HAVING COUNT(*) >= 1
ORDER BY mdn_banality ASC;

-- 5b. Are there types of medias producing more original interviews?
SELECT
    m.type,
    COUNT(*) AS nb_declarations,
    ROUND(AVG(f.banality_index)::NUMERIC, 4) AS avg_banality_index,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY f.banality_index) AS mdn_banality
FROM gold.dim_media m
JOIN gold.fact_declaration f ON m.id = f.media_id
GROUP BY m.type
HAVING COUNT(*) >= 1
ORDER BY mdn_banality ASC;