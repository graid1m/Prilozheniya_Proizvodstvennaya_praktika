"""Слой clean: конвертация raw CSV из MinIO в Parquet-варианты.

Все преобразования выполняются средствами DuckDB прямо в MinIO (httpfs):
raw CSV читается по s3:// и результат пишется обратно в бакет, без копирования на диск.

Варианты clean-слоя:
  clean/parquet_snappy/        — Parquet, сжатие snappy, один файл
  clean/parquet_zstd/          — Parquet, сжатие zstd, один файл
  clean/parquet_zstd_monthly/  — Parquet zstd, партиции Hive year=/month=/
  clean/parquet_zstd_daily/    — Parquet zstd, партиции Hive year=/month=/day=/

Схема: 9 исходных колонок + производные year, month, day (они же ключи партиций).
"""
import time

from duck_utils import connect
from lake_utils import delete_prefix, ensure_bucket, load_config, make_client

# CSV уже сгенерирован хронологически (по sale_ts), дополнительная сортировка не нужна.
SELECT_DATASET = """
SELECT
    sale_id,
    sale_ts,
    store_id,
    city,
    product_id,
    category,
    qty,
    price,
    payment,
    CAST(year(sale_ts) AS SMALLINT) AS year,
    CAST(month(sale_ts) AS TINYINT) AS month,
    CAST(day(sale_ts) AS TINYINT)  AS day
FROM read_csv(
    's3://{bucket}/raw/csv/sales.csv',
    header = true,
    columns = {
        'sale_id':'BIGINT', 'sale_ts':'TIMESTAMP', 'store_id':'INTEGER',
        'city':'VARCHAR', 'product_id':'INTEGER', 'category':'VARCHAR',
        'qty':'INTEGER', 'price':'DOUBLE', 'payment':'VARCHAR'
    }
)
"""

# (ключ варианта, префикс в бакете, доп. опции COPY)
VARIANTS = [
    ("parquet_snappy", "clean/parquet_snappy", "FORMAT PARQUET, COMPRESSION SNAPPY"),
    ("parquet_zstd", "clean/parquet_zstd", "FORMAT PARQUET, COMPRESSION ZSTD"),
    ("parquet_zstd_monthly", "clean/parquet_zstd_monthly",
     "FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (year, month)"),
    ("parquet_zstd_daily", "clean/parquet_zstd_daily",
     "FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (year, month, day)"),
]


def main():
    cfg = load_config()
    bucket = cfg["bucket"]
    client = make_client(cfg)
    ensure_bucket(client, bucket)
    con = connect()
    select_sql = SELECT_DATASET.replace("{bucket}", bucket)

    for name, prefix, options in VARIANTS:
        removed = delete_prefix(client, bucket, prefix)
        if removed:
            print(f"[{name}] удалено старых объектов: {removed}")
        t0 = time.perf_counter()
        if "PARTITION_BY" in options:
            target = f"s3://{bucket}/{prefix}/"
            copy_opts = options + ", OVERWRITE_OR_IGNORE true"
        else:
            target = f"s3://{bucket}/{prefix}/sales.parquet"
            copy_opts = options
        sql = f"COPY ({select_sql}) TO '{target}' ({copy_opts})"
        con.execute(sql)
        print(f"[{name}] готово за {time.perf_counter() - t0:.1f} с -> {target}")

    # Итоговая проверка состава clean-слоя
    for name, prefix, _ in VARIANTS:
        cnt, size = __import__("lake_utils").prefix_stats(client, bucket, prefix)
        print(f"[{name}] объектов: {cnt}, размер: {size / 1e6:.1f} МБ")


if __name__ == "__main__":
    main()
