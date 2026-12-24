-- Q1. Выручка за один конкретный месяц (март 2026) — проверка отсечения партиций.
-- Читает view src, построенное над выбранным вариантом хранения (см. benchmark.py).
SELECT ROUND(SUM(qty * price), 2) AS revenue
FROM src
WHERE year = 2026 AND month = 3;
