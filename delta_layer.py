"""Бонус «на отлично»: clean-слой как таблица Delta Lake в MinIO.

Что делает скрипт:
  1. Записывает clean-слой (5 млн строк, схема как у parquet_zstd) в Delta-таблицу
     s3://lake/delta/sales_clean средствами библиотеки deltalake (delta-rs).
  2. Показывает состояние версии 0: строки, выручка по категории «книги» за 2025 год.
  3. Обновляет часть строк: цена на книги за 2025 год увеличивается на 10%
     (UPDATE с предикатом) -> версия 1.
  4. Показывает «путешествие во времени»: читает версию 0 (до обновления) и версию 1,
     сравнивает метрики, печатает историю таблицы.

Запуск (из папки проекта):
    python delta_layer.py
"""
import time

from deltalake import DeltaTable, write_deltalake

from duck_utils import connect
from lake_utils import load_config, make_client, prefix_stats

DELTA_PREFIX = "delta/sales_clean"


def storage_options(cfg: dict) -> dict:
    return {
        "AWS_ENDPOINT_URL": f"http://{cfg['endpoint']}",
        "AWS_ACCESS_KEY_ID": cfg["user"],
        "AWS_SECRET_ACCESS_KEY": cfg["password"],
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true",
        "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
    }


def metric_deltalake(uri: str, opts: dict, version=None):
    """Метрики через deltalake (to_pyarrow_dataset) — резервный путь."""
    dt = DeltaTable(uri, version=version, storage_options=opts)
    tbl = dt.to_pyarrow_dataset().to_table(columns=["qty", "price", "category", "year"])
    import pyarrow.compute as pc
    revenue = pc.sum(pc.multiply(tbl["qty"], tbl["price"])).as_py()
    mask = pc.and_(pc.equal(tbl["category"], "книги"), pc.equal(tbl["year"], 2025))
    books = pc.sum(pc.multiply(tbl["qty"], tbl["price"]).filter(mask)).as_py()
    return {"rows": tbl.num_rows, "revenue": float(revenue), "books_2025": float(books)}, "deltalake"


def main():
    cfg = load_config()
    bucket = cfg["bucket"]
    opts = storage_options(cfg)
    uri = f"s3://{bucket}/{DELTA_PREFIX}"
    client = make_client(cfg)

    # 0. Чистим прошлую таблицу, чтобы скрипт был воспроизводимым
    removed = 0
    for obj in client.list_objects(bucket, prefix="delta/", recursive=True):
        if obj.object_name.startswith(f"{DELTA_PREFIX}/"):
            client.remove_object(bucket, obj.object_name)
            removed += 1
    if removed:
        print(f"Удалено объектов прошлой Delta-таблицы: {removed}")

    # 1. Запись clean-слоя как Delta-таблицы (порциями через Arrow RecordBatchReader)
    con = connect()
    t0 = time.perf_counter()
    arrow_tbl = con.sql(f"""
        SELECT sale_id, sale_ts, store_id, city, product_id, category,
               qty, price, payment, year, month, day
        FROM read_parquet('s3://{bucket}/clean/parquet_zstd/sales.parquet')
    """).to_arrow_table()
    write_deltalake(uri, arrow_tbl, mode="overwrite", storage_options=opts)
    print(f"Delta-таблица записана за {time.perf_counter() - t0:.1f} с -> {uri}")

    cnt, size = prefix_stats(client, bucket, "delta")
    print(f"Объектов в s3://{bucket}/delta: {cnt}, размер: {size / 1e6:.1f} МБ")

    def metrics(version):
        """Чтение конкретной версии Delta-таблицы (time travel — параметр version)."""
        return metric_deltalake(uri, opts, version=version)

    # 2. Версия 0 — до обновления
    dt = DeltaTable(uri, storage_options=opts)
    print(f"\nВерсия {dt.version()} (до обновления), файлов данных: {len(dt.file_uris())}")
    m0, how = metrics(0)
    print(f"  [{how}] строк: {m0['rows']:,}, выручка всего: {m0['revenue']:,.2f}, "
          f"книги за 2025: {m0['books_2025']:,.2f}")

    # 3. Обновление части строк: +10% к цене книг за 2025 год
    t0 = time.perf_counter()
    up = dt.update(
        updates={"price": "ROUND(price * 1.1, 2)"},
        predicate="category = 'книги' AND year = 2025",
    )
    print(f"\nСделано обновление (UPDATE ... WHERE category='книги' AND year=2025): "
          f"{up} за {time.perf_counter() - t0:.1f} с")

    dt1 = DeltaTable(uri, storage_options=opts)
    print(f"Версия {dt1.version()} (после обновления), файлов данных: {len(dt1.file_uris())}")
    m1, how = metrics(1)
    print(f"  [{how}] строк: {m1['rows']:,}, выручка всего: {m1['revenue']:,.2f}, "
          f"книги за 2025: {m1['books_2025']:,.2f}")

    # 4. Путешествие во времени: чтение версии 0 после появления версии 1
    m0_again, how = metrics(0)
    print(f"\nПутешествие во времени — читаем версию 0 ПОСЛЕ обновления:")
    print(f"  [{how}] строк: {m0_again['rows']:,}, выручка всего: {m0_again['revenue']:,.2f}, "
          f"книги за 2025: {m0_again['books_2025']:,.2f}")
    print(f"  книги за 2025: версия 0 = {m0_again['books_2025']:,.2f}, "
          f"версия 1 = {m1['books_2025']:,.2f}, отношение = "
          f"{m1['books_2025'] / m0_again['books_2025']:.4f} (ожидалось 1.1000)")

    # Проверки
    assert m0["rows"] == m1["rows"] == 5_000_000
    assert abs(m0_again["books_2025"] - m0["books_2025"]) < 0.01, "версия 0 изменилась!"
    assert abs(m1["books_2025"] / m0_again["books_2025"] - 1.1) < 0.001
    assert abs(m1["revenue"] - m0_again["revenue"] - (m1["books_2025"] - m0_again["books_2025"])) < 0.01

    # История таблицы
    hist = DeltaTable(uri, storage_options=opts).history()
    print("\nИстория таблицы:")
    for h in hist:
        print(f"  версия {h.get('version')}: {h.get('operation')} "
              f"({h.get('operationParameters', {})})")
    print("\nВсе проверки Delta Lake пройдены.")


if __name__ == "__main__":
    main()
