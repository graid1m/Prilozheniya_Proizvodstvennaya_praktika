-- Q2. Топ-10 товаров по выручке за всё время (чтение трёх колонок из многих).
SELECT
    product_id,
    ROUND(SUM(qty * price), 2) AS revenue
FROM src
GROUP BY product_id
ORDER BY revenue DESC, product_id
LIMIT 10;
