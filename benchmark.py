"""Бенчмарк вариантов хранения (ТЗ DE-9).

Для каждого варианта хранения создаётся view src над файлами в MinIO (DuckDB httpfs,
без копирования на диск), затем выполняются Q1, Q2, Q3 из sql/*.sql:
  - 1 прогревочный прогон (не замеряется, прогрев HTTP-соединений и кэшей),
  - 3 замеренных прогона, в таблицу идёт медиана.
Дополнительно для каждого варианта и запроса сохраняется EXPLAIN ANALYZE
в results/explain/, а сводка — в results/results.md, results/results.csv,
results/timings.csv (все три прогона) и results/summary.json.

Запуск (из папки проекта):
    python benchmark.py
"""
import argparse
import json
import re
import statistics
import time
from pathlib import Path

from duck_utils import connect
from lake_utils import ROOT, load_config, make_client, prefix_stats

COLUMNS_CSV = (
    "{'sale_id':'BIGINT', 'sale_ts':'TIMESTAMP', 'store_id':'INTEGER', "
    "'city':'VARCHAR', 'product_id':'INTEGER', 'category':'VARCHAR', "
    "'qty':'INTEGER', 'price':'DOUBLE', 'payment':'VARCHAR'}"
)

# (название для таблицы, slug, тип источника, префикс для размера)
VARIANTS = [
    ("CSV", "csv", "csv", "raw/csv"),
    ("CSV + gzip", "csv_gzip", "csv", "raw/csv_gzip"),
    ("Parquet snappy", "parquet_snappy", "parquet", "clean/parquet_snappy"),
    ("Parquet zstd", "parquet_zstd", "parquet", "clean/parquet_zstd"),
    ("Parquet zstd + партиции по месяцам", "parquet_zstd_monthly", "hive",
     "clean/parquet_zstd_monthly"),
    ("Parquet zstd + партиции по дням", "parquet_zstd_daily", "hive",
     "clean/parquet_zstd_daily"),
]

QUERIES = ["q1", "q2", "q3"]


def source_view_sql(kind: str, bucket: str, prefix: str) -> str:
    """SQL для view src, приводящего любой вариант к единой логической схеме."""
    if kind == "csv":
        names = {"raw/csv": "raw/csv/sales.csv",
                 "raw/csv_gzip": "raw/csv_gzip/sales.csv.gz"}
        path = f"s3://{bucket}/{names[prefix]}"
        return f"""
            CREATE OR REPLACE VIEW src AS
            SELECT *,
                   CAST(year(sale_ts)  AS SMALLINT) AS year,
                   CAST(month(sale_ts) AS TINYINT)  AS month,
                   CAST(day(sale_ts)   AS TINYINT)  AS day
            FROM read_csv('{path}', header = true, columns = {COLUMNS_CSV})
        """
    if kind == "parquet":
        path = f"s3://{bucket}/{prefix}/sales.parquet"
        return f"""
            CREATE OR REPLACE VIEW src AS
            SELECT * FROM read_parquet('{path}')
        """
    # hive-партиции: year/month/day — колонки из пути
    path = f"s3://{bucket}/{prefix}/**/*.parquet"
    return f"""
        CREATE OR REPLACE VIEW src AS
        SELECT * FROM read_parquet('{path}', hive_partitioning = true)
    """


def run_once(con, sql: str):
    """Выполняет запрос целиком (выбирает все строки результата)."""
    cur = con.execute(sql)
    rows = cur.fetchall()
    return rows


def explain_analyze(con, sql: str) -> str:
    rows = con.execute("EXPLAIN ANALYZE " + sql).fetchall()
    return "\n".join(str(r[1]) for r in rows)


def extract_files_read(plan: str):
    """Число файлов, реально прочитанных запросом, из текста EXPLAIN ANALYZE."""
    patterns = [
        r"Total Files Read:\s*(\d+)",
        r"Files Read:\s*(\d+)",
        r"SCAN.*?Files:\s*(\d+)",
    ]
    total = None
    for pat in patterns:
        found = re.findall(pat, plan, flags=re.IGNORECASE)
        if found:
            total = sum(int(x) for x in found)
            break
    return total


def main():
    parser = argparse.ArgumentParser(description="Бенчмарк вариантов хранения (DE-9)")
    parser.add_argument("--runs", type=int, default=3, help="число замеренных прогонов")
    parser.add_argument("--results-dir", default=str(ROOT / "results"))
    args = parser.parse_args()

    out_dir = Path(args.results_dir)
    explain_dir = out_dir / "explain"
    out_dir.mkdir(parents=True, exist_ok=True)
    explain_dir.mkdir(parents=True, exist_ok=True)

    sql_dir = ROOT / "sql"
    queries = {q: (sql_dir / f"{q}.sql").read_text(encoding="utf-8") for q in QUERIES}

    cfg = load_config()
    bucket = cfg["bucket"]
    client = make_client(cfg)
    con = connect()  # httpfs загружен, секрет MinIO создан

    # Проверка доступности расширения httpfs
    ext = con.execute("SELECT extension_name, loaded, installed FROM duckdb_extensions() "
                      "WHERE extension_name = 'httpfs'").fetchall()
    print("httpfs:", ext)

    summary = []
    timing_rows = []

    for variant, slug, kind, prefix in VARIANTS:
        files, size_bytes = prefix_stats(client, bucket, prefix)
        print(f"\n=== {variant}: файлов {files}, размер {size_bytes / 1e6:.1f} МБ")
        con.execute(source_view_sql(kind, bucket, prefix))
        # Контроль числа строк в источнике (не замеряется)
        n_rows = con.execute("SELECT COUNT(*) FROM src").fetchone()[0]
        print(f"    строк в источнике: {n_rows:,}")
        assert n_rows == 5_000_000, f"ожидалось 5 000 000 строк, получено {n_rows}"

        row = {
            "variant": variant, "slug": slug,
            "files": files, "size_bytes": size_bytes,
            "size_mb": round(size_bytes / 1e6, 2),
            "rows": n_rows,
        }

        for q in QUERIES:
            sql = queries[q]
            # прогрев (не замеряется)
            run_once(con, sql)
            times = []
            for run_idx in range(1, args.runs + 1):
                t0 = time.perf_counter()
                result = run_once(con, sql)
                dt = time.perf_counter() - t0
                times.append(dt)
                timing_rows.append({
                    "variant": variant, "slug": slug, "query": q.upper(),
                    "run": run_idx, "seconds": round(dt, 4),
                })
            median = statistics.median(times)
            row[f"{q}_s"] = median
            row[f"{q}_runs"] = [round(t, 4) for t in times]
            row[f"{q}_result"] = str(result)[:300]
            print(f"    {q.upper()}: прогоны {[round(t, 4) for t in times]} -> медиана {median:.4f} с")

        summary.append(row)

    # EXPLAIN ANALYZE по каждому варианту и запросу
    print("\nСохранение EXPLAIN ANALYZE...")
    for variant, slug, kind, prefix in VARIANTS:
        con.execute(source_view_sql(kind, bucket, prefix))
        for q in QUERIES:
            plan = explain_analyze(con, queries[q])
            (explain_dir / f"{slug}_{q}.txt").write_text(plan, encoding="utf-8")
            files_read = extract_files_read(plan)
            item = next(r for r in summary if r["slug"] == slug)
            item[f"{q}_files_read"] = files_read
            print(f"    {slug} {q.upper()}: прочитано файлов = {files_read}")

    # Таблица результатов в формате ТЗ
    header = ["Вариант", "Размер", "Q1, с", "Q2, с", "Q3, с"]
    md_lines = [
        "# Результаты экспериментов",
        "",
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * len(header)) + " |",
    ]
    for r in summary:
        md_lines.append(
            f"| {r['variant']} | {r['size_mb']:.2f} МБ | "
            f"{r['q1_s']:.3f} | {r['q2_s']:.3f} | {r['q3_s']:.3f} |"
        )
    md_lines += [
        "",
        "Медиана 3 замеренных прогонов после 1 прогревочного. "
        "Все запросы выполняются DuckDB с расширением httpfs напрямую к файлам в MinIO.",
        "",
        "## Детали",
        "",
        "| Вариант | Файлов | Размер, байт | Строк | Q1 (3 прогона, с) | Q2 (3 прогона, с) | Q3 (3 прогона, с) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in summary:
        md_lines.append(
            f"| {r['variant']} | {r['files']} | {r['size_bytes']} | {r['rows']} | "
            f"{', '.join(f'{t:.3f}' for t in r['q1_runs'])} | "
            f"{', '.join(f'{t:.3f}' for t in r['q2_runs'])} | "
            f"{', '.join(f'{t:.3f}' for t in r['q3_runs'])} |"
        )
    md_lines += [
        "",
        "## Отсечение партиций (Q1: март 2026)",
        "",
        "| Вариант | Файлов всего | Файлов прочитано запросом (EXPLAIN ANALYZE) |",
        "| --- | --- | --- |",
    ]
    for r in summary:
        md_lines.append(f"| {r['variant']} | {r['files']} | {r['q1_files_read']} |")
    md_lines += [
        "",
        "Подробные планы с временем выполнения — в `results/explain/<вариант>_<запрос>.txt`.",
        "",
    ]
    (out_dir / "results.md").write_text("\n".join(md_lines), encoding="utf-8")

    import csv as _csv
    with open(out_dir / "results.csv", "w", encoding="utf-8", newline="") as f:
        w = _csv.DictWriter(
            f, fieldnames=["variant", "size_bytes", "size_mb", "files", "q1_s", "q2_s", "q3_s"],
            extrasaction="ignore")
        w.writeheader()
        for r in summary:
            w.writerow({
                "variant": r["variant"], "size_bytes": r["size_bytes"],
                "size_mb": r["size_mb"], "files": r["files"],
                "q1_s": round(r["q1_s"], 4), "q2_s": round(r["q2_s"], 4),
                "q3_s": round(r["q3_s"], 4),
            })

    with open(out_dir / "timings.csv", "w", encoding="utf-8", newline="") as f:
        w = _csv.DictWriter(f, fieldnames=["variant", "slug", "query", "run", "seconds"])
        w.writeheader()
        w.writerows(timing_rows)

    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\nТаблица результатов:")
    print("\n".join(md_lines[:len(summary) + 4]))
    print(f"\nФайлы сохранены в {out_dir}")


if __name__ == "__main__":
    main()
