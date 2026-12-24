-- Q3. Средний чек по городам за один год (2025).
-- Средний чек = выручка / число продаж (строк-чеков) за год.
SELECT
    city,
    ROUND(SUM(qty * price) / COUNT(*), 2) AS avg_check
FROM src
WHERE year = 2025
GROUP BY city
ORDER BY city;
