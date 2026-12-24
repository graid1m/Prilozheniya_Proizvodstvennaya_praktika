"""Независимая сверка слоёв озера данных (ТЗ DE-9).

Проверяет:
  - во всех вариантах raw/clean ровно 5 000 000 строк;
  - агрегаты curated-слоя совпадают с пересчётом по исходному CSV (контрольные суммы);
  - results/results.csv заполнен по всем 6 вариантам, значения положительны.
Запуск: python verify.py
"""
import csv

from duck_utils import connect
from lake_utils import ROOT, load_config

EXPECTED_ROWS = 5_000_000


def main():
    cfg = load_config()
    b = cfg["bucket"]
    con = connect()

    sources = {
        "raw/csv": f"read_csv('s3://{b}/raw/csv/sales.csv', header=true)",
        "raw/csv_gzip": f"read_csv('s3://{b}/raw/csv_gzip/sales.csv.gz', header=true)",
        "clean/parquet_snappy": f"read_parquet('s3://{b}/clean/parquet_snappy/sales.parquet')",
        "clean/parquet_zstd": f"read_parquet('s3://{b}/clean/parquet_zstd/sales.parquet')",
        "clean/parquet_zstd_monthly": (
            f"read_parquet('s3://{b}/clean/parquet_zstd_monthly/**/*.parquet', hive_partitioning=true)"),
        "clean/parquet_zstd_daily": (
            f"read_parquet('s3://{b}/clean/parquet_zstd_daily/**/*.parquet', hive_partitioning=true)"),
    }
    print("== Число строк и контрольная сумма выручки по вариантам")
    totals = {}
    for name, src in sources.items():
        n, rev = con.execute(
            f"SELECT COUNT(*), ROUND(SUM(qty * price), 2) FROM {src}").fetchone()
        totals[name] = rev
        status = "OK" if n == EXPECTED_ROWS else "FAIL"
        print(f"  [{status}] {name}: строк {n:,}, выручка {rev:,.2f}")
        assert n == EXPECTED_ROWS, f"{name}: ожидалось {EXPECTED_ROWS}, получено {n}"
    rev_values = set(totals.values())
    assert len(rev_values) == 1, f"выручка в вариантах не совпадает: {totals}"
    print(f"  Все варианты дают одинаковую выручку: {next(iter(rev_values)):,.2f}")

    print("== curated-слой против пересчёта по raw CSV")
    # 1) выручка по дням и магазинам
    cur1 = f"read_parquet('s3://{b}/curated/revenue_by_day_store/data.parquet')"
    n1, rev1 = con.execute(f"SELECT COUNT(*), ROUND(SUM(revenue), 2) FROM {cur1}").fetchone()
    ref1 = con.execute(f"""
        SELECT COUNT(*), ROUND(SUM(qty_price), 2) FROM (
            SELECT CAST(sale_ts AS DATE) AS d, store_id, city, SUM(qty * price) AS qty_price
            FROM read_csv('s3://{b}/raw/csv/sales.csv', header=true)
            GROUP BY 1, 2, 3 ORDER BY 1, 2
        )
    """).fetchone()
    print(f"  revenue_by_day_store: строк {n1} (эталон {ref1[0]}), выручка {rev1:,.2f} (эталон {ref1[1]:,.2f})")
    assert n1 == ref1[0] == 36_500 and rev1 == ref1[1]

    # 2) выручка по категориям и месяцам
    cur2 = f"read_parquet('s3://{b}/curated/revenue_by_category_month/data.parquet')"
    n2, rev2 = con.execute(f"SELECT COUNT(*), ROUND(SUM(revenue), 2) FROM {cur2}").fetchone()
    ref2 = con.execute(f"""
        SELECT COUNT(*), ROUND(SUM(revenue), 2) FROM (
            SELECT year(sale_ts) AS y, month(sale_ts) AS m, category,
                   ROUND(SUM(qty * price), 2) AS revenue
            FROM read_csv('s3://{b}/raw/csv/sales.csv', header=true)
            GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
        )
    """).fetchone()
    print(f"  revenue_by_category_month: строк {n2} (эталон {ref2[0]}), выручка {rev2:,.2f} (эталон {ref2[1]:,.2f})")
    assert n2 == ref2[0] == 288 and abs(rev2 - ref2[1]) < 0.05

    # Точечная сверка одной строки агрегата
    row = con.execute(f"""
        SELECT * FROM {cur2} WHERE year = 2026 AND month = 3 AND category = 'книги'
    """).fetchone()
    ref_row = con.execute(f"""
        SELECT COUNT(*), ROUND(SUM(qty * price), 2) FROM read_csv('s3://{b}/raw/csv/sales.csv', header=true)
        WHERE year(sale_ts) = 2026 AND month(sale_ts) = 3 AND category = 'книги'
    """).fetchone()
    print(f"  Точечная сверка (2026-03, книги): curated={row}, raw={ref_row}")
    # row = (year, month, category, items, sales_count, revenue, avg_check)
    assert row[4] == ref_row[0] and abs(row[5] - ref_row[1]) < 0.01

    print("== Таблица результатов results/results.csv")
    with open(ROOT / "results" / "results.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 6, f"ожидалось 6 строк, получено {len(rows)}"
    for r in rows:
        for col in ("size_bytes", "q1_s", "q2_s", "q3_s"):
            assert float(r[col]) > 0, f"{r['variant']}: {col} <= 0"
        print(f"  {r['variant']}: {r['size_mb']} МБ, Q1={r['q1_s']} с, "
              f"Q2={r['q2_s']} с, Q3={r['q3_s']} с")
    print("\nВсе проверки пройдены.")


if __name__ == "__main__":
    main()
