"""Слой curated: агрегаты для аналитики из clean-слоя (Parquet zstd) в Parquet.

Результаты (DuckDB пишет прямо в MinIO):
  curated/revenue_by_day_store/data.parquet       — выручка по дням и магазинам
  curated/revenue_by_category_month/data.parquet  — выручка по категориям и месяцам
"""
import time

from duck_utils import connect
from lake_utils import delete_prefix, ensure_bucket, load_config, make_client, prefix_stats

SRC = "read_parquet('s3://{bucket}/clean/parquet_zstd/sales.parquet')"

AGGREGATES = {
    "revenue_by_day_store": f"""
        SELECT
            CAST(sale_ts AS DATE)      AS sale_date,
            store_id,
            city,
            SUM(qty)                   AS items,
            COUNT(*)                   AS sales_count,
            ROUND(SUM(qty * price), 2) AS revenue
        FROM {SRC}
        GROUP BY 1, 2, 3
        ORDER BY 1, 2, 3
    """,
    "revenue_by_category_month": f"""
        SELECT
            year,
            month,
            category,
            SUM(qty)                   AS items,
            COUNT(*)                   AS sales_count,
            ROUND(SUM(qty * price), 2) AS revenue,
            ROUND(SUM(qty * price) / COUNT(*), 2) AS avg_check
        FROM {SRC}
        GROUP BY 1, 2, 3
        ORDER BY 1, 2, 3
    """,
}


def main():
    cfg = load_config()
    bucket = cfg["bucket"]
    client = make_client(cfg)
    ensure_bucket(client, bucket)
    con = connect()
    src = SRC.format(bucket=bucket)

    for name, agg in AGGREGATES.items():
        prefix = f"curated/{name}"
        delete_prefix(client, bucket, prefix)
        t0 = time.perf_counter()
        sql = f"""
            COPY ({agg.format(bucket=bucket)})
            TO 's3://{bucket}/{prefix}/data.parquet'
            (FORMAT PARQUET, COMPRESSION ZSTD)
        """
        con.execute(sql)
        cnt, size = prefix_stats(client, bucket, prefix)
        print(f"[{name}] готово за {time.perf_counter() - t0:.2f} с, "
              f"объектов: {cnt}, размер: {size / 1e6:.2f} МБ")

        rows = con.execute(
            f"SELECT COUNT(*) FROM read_parquet('s3://{bucket}/{prefix}/data.parquet')"
        ).fetchone()[0]
        print(f"[{name}] строк в агрегате: {rows}")


if __name__ == "__main__":
    main()
