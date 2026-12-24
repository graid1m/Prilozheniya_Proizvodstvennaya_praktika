"""Генератор сырых данных интернет-магазина для озера данных (ТЗ DE-9).

Генерирует 5 млн строк продаж за 2 года порциями (фиксированный seed,
детерминированный результат) и сразу пишет два CSV-файла:
  data-local/raw/sales.csv       — без сжатия
  data-local/raw/sales.csv.gz    — gzip
Затем выгружает оба файла в MinIO в слой raw: raw/csv/ и raw/csv_gzip/.

Запуск:
    python generate.py            # сгенерировать и выгрузить
    python generate.py --no-upload
"""
import argparse
import gzip
import time
from pathlib import Path

import numpy as np
import pandas as pd

from lake_utils import ROOT, ensure_bucket, load_config, make_client

CITIES = [
    "Владивосток", "Хабаровск", "Москва", "Санкт-Петербург", "Новосибирск",
    "Екатеринбург", "Казань", "Краснодар", "Самара", "Иркутск",
]
CATEGORIES = [
    "электроника", "одежда", "продукты", "бытовая техника", "косметика", "книги",
    "спорт", "игрушки", "мебель", "авто", "зоотовары", "аксессуары",
]
# базовая цена категории, руб.
CATEGORY_BASE_PRICE = np.array([
    15000.0, 2500.0, 450.0, 9000.0, 1200.0, 700.0,
    3500.0, 1500.0, 12000.0, 4500.0, 800.0, 600.0,
])
PAYMENTS = ["карта", "наличные", "онлайн", "СБП"]
PAYMENT_PROBS = [0.50, 0.15, 0.25, 0.10]
QTY_VALUES = [1, 2, 3, 4, 5]
QTY_PROBS = [0.50, 0.25, 0.15, 0.07, 0.03]
STORE_COUNT = 50
PRODUCT_COUNT = 2000
COLUMNS = ["sale_id", "sale_ts", "store_id", "city", "product_id",
           "category", "qty", "price", "payment"]


def generate(rows: int, seed: int, start: str, end: str, chunk: int, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "sales.csv"
    gz_path = out_dir / "sales.csv.gz"

    rng = np.random.default_rng(seed)
    start_ts = np.datetime64(start, "s")
    end_ts = np.datetime64(end, "s")
    span_sec = int((end_ts - start_ts).astype("int64"))

    # Моменты времени генерируем порциями и сортируем: строки идут хронологически,
    # поэтому row group статистики Parquet дают эффект отсечения.
    ts_sec = np.empty(rows, dtype=np.int64)
    step = min(chunk * 4, rows)
    for i in range(0, rows, step):
        n = min(step, rows - i)
        ts_sec[i:i + n] = rng.integers(0, span_sec, size=n)
    ts_sec.sort()

    cities_arr = np.array(CITIES)
    categories_arr = np.array(CATEGORIES)

    t0 = time.perf_counter()
    with open(csv_path, "w", encoding="utf-8", newline="") as f_plain, \
            gzip.open(gz_path, "wt", encoding="utf-8", newline="", compresslevel=6) as f_gz:
        for first, offset in enumerate(range(0, rows, chunk)):
            n = min(chunk, rows - offset)
            sale_id = np.arange(offset + 1, offset + n + 1, dtype=np.int64)
            sale_ts = start_ts + ts_sec[offset:offset + n].astype("timedelta64[s]")
            store_id = rng.integers(1, STORE_COUNT + 1, size=n)
            # 50 магазинов -> 10 городов, по 5 магазинов на город
            city = cities_arr[(store_id - 1) // (STORE_COUNT // len(CITIES))]
            product_id = rng.integers(1, PRODUCT_COUNT + 1, size=n)
            # 2000 товаров -> 12 категорий
            cat_idx = (product_id - 1) % len(CATEGORIES)
            category = categories_arr[cat_idx]
            qty = rng.choice(QTY_VALUES, size=n, p=QTY_PROBS).astype(np.int64)
            price = np.round(
                CATEGORY_BASE_PRICE[cat_idx] * np.exp(rng.normal(0.0, 0.25, size=n)), 2
            )
            payment = rng.choice(PAYMENTS, size=n, p=PAYMENT_PROBS)

            df = pd.DataFrame({
                "sale_id": sale_id,
                "sale_ts": pd.to_datetime(sale_ts),
                "store_id": store_id.astype(np.int64),
                "city": city,
                "product_id": product_id.astype(np.int64),
                "category": category,
                "qty": qty,
                "price": price,
                "payment": payment,
            }, columns=COLUMNS)
            for f in (f_plain, f_gz):
                df.to_csv(f, index=False, header=(first == 0),
                          date_format="%Y-%m-%d %H:%M:%S")
            if first % 4 == 0 or offset + n >= rows:
                print(f"  сгенерировано {offset + n:,} / {rows:,} строк")

    elapsed = time.perf_counter() - t0
    print(f"CSV записан за {elapsed:.1f} с: {csv_path.name} "
          f"({csv_path.stat().st_size / 1e6:.1f} МБ), "
          f"{gz_path.name} ({gz_path.stat().st_size / 1e6:.1f} МБ)")
    return csv_path, gz_path


def upload(csv_path: Path, gz_path: Path):
    cfg = load_config()
    client = make_client(cfg)
    ensure_bucket(client, cfg["bucket"])
    bucket = cfg["bucket"]

    for local, key in ((csv_path, "raw/csv/sales.csv"), (gz_path, "raw/csv_gzip/sales.csv.gz")):
        t0 = time.perf_counter()
        client.fput_object(bucket, key, str(local), content_type="text/csv")
        print(f"  загружено s3://{bucket}/{key} за {time.perf_counter() - t0:.1f} с")


def main():
    parser = argparse.ArgumentParser(description="Генератор raw-слоя (DE-9)")
    parser.add_argument("--rows", type=int, default=5_000_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--start", default="2025-01-01 00:00:00")
    parser.add_argument("--end", default="2026-12-31 23:59:59")
    parser.add_argument("--chunk", type=int, default=250_000)
    parser.add_argument("--out-dir", default=str(ROOT / "data-local" / "raw"))
    parser.add_argument("--no-upload", action="store_true")
    args = parser.parse_args()

    print(f"Генерация {args.rows:,} строк, seed={args.seed}, "
          f"период {args.start} .. {args.end}, порция {args.chunk:,}")
    csv_path, gz_path = generate(
        args.rows, args.seed, args.start, args.end, args.chunk, Path(args.out_dir)
    )
    if not args.no_upload:
        print("Загрузка в MinIO...")
        upload(csv_path, gz_path)
    print("Готово.")


if __name__ == "__main__":
    main()
