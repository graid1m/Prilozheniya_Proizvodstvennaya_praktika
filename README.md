# DE-9. Озеро данных на MinIO и Parquet

Учебный проект: объектное хранилище MinIO, слои `raw → clean → curated`, запросы DuckDB с расширением `httpfs` прямо к файлам в MinIO (без копирования на диск) и экспериментальное сравнение форматов хранения — CSV (обычный и gzip) и Parquet (snappy, zstd, с партициями по месяцам и по дням).

## Характеристики компьютера (на нём выполнены замеры)

| Параметр | Значение |
| --- | --- |
| ОС | Windows 11 Домашняя, 64-бит |
| Процессор | 12th Gen Intel(R) Core(TM) i5-12450H (8 ядер / 12 потоков) |
| Оперативная память | 15,7 ГБ (Docker Desktop VM: 8 ГБ, 12 CPU) |
| Диск | WD PC SN740 1 ТБ NVMe SSD (C:) |
| Docker | Docker Desktop 29.8.2, Linux-контейнеры (WSL2) |
| MinIO | RELEASE.2025-10-15T17-29-55Z (образ `alpine/minio`, см. примечание ниже) |
| Python / DuckDB | Python 3.13.14, DuckDB 2.0.1 (httpfs), pandas 3.1.2, pyarrow 27.0.0 |

> Примечание об образе MinIO: официальный `minio/minio` в Docker Hub на момент выполнения (24.12.2026) недоступен (`pull access denied`, репозиторий удалён), поэтому в `docker-compose.yml` используется зеркало с тем же бинарником MinIO — `alpine/minio:RELEASE.2025-10-15T17-29-55Z`. В образе пользователь `minio` (uid 1000), а именованный том принадлежит root, поэтому добавлен `user: "0:0"`. Healthcheck проверяет `/minio/health/live` через wget.

## Структура репозитория

```
de-9-data-lake/
├── docker-compose.yml        # MinIO: API localhost:9000, консоль localhost:9001
├── .env.example              # шаблон ключей и параметров (реальный .env в .gitignore)
├── .gitignore
├── requirements.txt
├── lake_utils.py             # чтение .env, клиент MinIO, статистика префиксов
├── duck_utils.py             # DuckDB + httpfs + секрет S3 к MinIO
├── generate.py               # генератор 5 млн строк (seed=42, порциями по 250 тыс.)
├── convert.py                # raw CSV → 4 варианта Parquet в MinIO
├── curated.py                # 2 агрегата curated-слоя из clean (Parquet zstd)
├── benchmark.py              # замеры Q1–Q3 по всем вариантам, таблица, EXPLAIN ANALYZE
├── plot_results.py           # график размер/время → results/chart.png
├── verify.py                 # независимая сверка слоёв и контрольных сумм
├── delta_layer.py            # бонус: Delta Lake (запись, UPDATE, time travel)
├── sql/q1.sql, q2.sql, q3.sql
├── results/
│   ├── results.md, results.csv, timings.csv, summary.json
│   ├── chart.png
│   └── explain/<вариант>_<запрос>.txt   # 18 планов EXPLAIN ANALYZE
├── conclusions.md            # выводы на 1 страницу
└── data-local/raw/           # локальные sales.csv и sales.csv.gz (в .gitignore)
```

## Слои данных в MinIO (бакет `lake`)

| Слой | Ключ в бакете | Формат | Файлов | Размер |
| --- | --- | --- | --- | --- |
| raw | `raw/csv/sales.csv` | CSV без сжатия | 1 | 469,18 МБ |
| raw | `raw/csv_gzip/sales.csv.gz` | CSV + gzip | 1 | 85,34 МБ |
| clean | `clean/parquet_snappy/sales.parquet` | Parquet snappy | 1 | 97,65 МБ |
| clean | `clean/parquet_zstd/sales.parquet` | Parquet zstd | 1 | 60,11 МБ |
| clean | `clean/parquet_zstd_monthly/year=YYYY/month=MM/…` | Parquet zstd, Hive-партиции по месяцу | 24 | 60,23 МБ |
| clean | `clean/parquet_zstd_daily/year=YYYY/month=MM/day=DD/…` | Parquet zstd, Hive-партиции по дню | 730 | 64,56 МБ |
| curated | `curated/revenue_by_day_store/data.parquet` | выручка по дням и магазинам | 1 | 0,24 МБ, 36 500 строк |
| curated | `curated/revenue_by_category_month/data.parquet` | выручка по категориям и месяцам | 1 | 0,01 МБ, 288 строк |
| бонус | `delta/sales_clean/` | Delta Lake (clean-слой) | — | ≈101 МБ |

Исходная схема: `sale_id BIGINT, sale_ts TIMESTAMP, store_id INT (1–50), city VARCHAR (10 городов), product_id INT (1–2000), category VARCHAR (12 категорий), qty INT, price DOUBLE, payment VARCHAR (карта/наличные/онлайн/СБП)`. Период: 2025-01-01 00:00:00 – 2026-12-31 23:59:59, 5 000 000 строк, `seed=42`. В clean-слое добавлены производные колонки `year, month, day` — они же ключи Hive-партиций; строки идут хронологически (по `sale_ts`).

## Запуск с нуля

```powershell
# из папки de-9-data-lake
Copy-Item .env.example .env          # при необходимости поменяйте ключи
docker compose up -d                 # MinIO, проверка: http://localhost:9000/minio/health/live

python -m venv ..\.venv-de9
..\.venv-de9\Scripts\python.exe -m pip install -r requirements.txt

..\.venv-de9\Scripts\python.exe generate.py     # 5 млн строк → data-local/raw, выгрузка в raw/
..\.venv-de9\Scripts\python.exe convert.py      # clean: 4 варианта Parquet в MinIO
..\.venv-de9\Scripts\python.exe curated.py      # curated: 2 агрегата
..\.venv-de9\Scripts\python.exe benchmark.py    # замеры → results/results.{md,csv}, explain/
..\.venv-de9\Scripts\python.exe plot_results.py # график → results/chart.png
..\.venv-de9\Scripts\python.exe verify.py       # сверка слоёв и результатов
..\.venv-de9\Scripts\python.exe delta_layer.py  # бонус: Delta Lake
```

Консоль MinIO: http://localhost:9001 (логин/пароль из `.env`). Все скрипты идемпотентны: перед записью префиксы в бакете очищаются.

## Как устроены запросы

`benchmark.py` для каждого варианта создаёт view `src` над файлами в MinIO через `read_csv`/`read_parquet` с `hive_partitioning = true` (DuckDB + httpfs, секрет S3 создаётся из `.env`). SQL-запросы лежат в `sql/q1.sql`, `sql/q2.sql`, `sql/q3.sql` и одинаковы для всех вариантов:

- **Q1** — выручка за март 2026: `SUM(qty*price)` с фильтром `year = 2026 AND month = 3`;
- **Q2** — топ-10 товаров по выручке за всё время: `GROUP BY product_id ORDER BY revenue DESC LIMIT 10`;
- **Q3** — средний чек по городам за 2025 год: `SUM(qty*price)/COUNT(*)`, `GROUP BY city`.

Методика замера: на каждый вариант и запрос — 1 прогревочный прогон (не замеряется) и 3 замеренных; в таблицу идёт медиана; время — `time.perf_counter()` вокруг полного выполнения с выборкой всех строк результата. Для каждого варианта и запроса сохранён `EXPLAIN ANALYZE` (`results/explain/`).

## Результаты

| Вариант | Размер | Q1, с | Q2, с | Q3, с |
| --- | --- | --- | --- | --- |
| CSV | 469,18 МБ | 0,432 | 0,357 | 0,454 |
| CSV + gzip | 85,34 МБ | 1,864 | 1,801 | 1,820 |
| Parquet snappy | 97,65 МБ | 0,010 | 0,023 | 0,022 |
| Parquet zstd | 60,11 МБ | 0,011 | 0,031 | 0,022 |
| Parquet zstd + партиции по месяцам | 60,23 МБ | 0,009 | 0,032 | 0,022 |
| Parquet zstd + партиции по дням | 64,56 МБ | 0,118 | 0,202 | 0,156 |

Таблица формируется скриптом `benchmark.py` (`results/results.md`, `results/results.csv`, все 3 прогона — `results/timings.csv`, сводка — `results/summary.json`). График: `results/chart.png`. Развёрнутые выводы — `conclusions.md`.

### Отсечение партиций (EXPLAIN ANALYZE, Q1 — март 2026)

| Вариант | Файлов всего | Прочитано запросом | Комментарий |
| --- | --- | --- | --- |
| CSV, CSV + gzip, Parquet snappy, Parquet zstd | 1 | 1 | `Row Groups Scanned: 3 / 41` у zstd — отсечение по статистике row group |
| Parquet zstd + месяцы | 24 | 1 | `File Filters: (year = 2026)(month = 3)`; `Scanning Files: 1/24` |
| Parquet zstd + дни | 730 | 31 | `Scanning Files: 31/730` — 31 маленький файл вместо 1 |

### Проблема мелких файлов

Дневные партиции дают 730 файлов по ≈88 КБ: Q2 — 0,202 с против 0,032 с на месячных (в 6,3 раза), Q1 — 0,118 против 0,009 с (в 12,4 раза), Q3 — 0,156 против 0,022 с (в 7 раз); размер вырос с 60,2 до 64,6 МБ. Это и есть цена мелких файлов: HTTP-запрос и footer на каждый файл, один row group в файле, слабее статистика и сжатие.

## Бонус «на отлично»: Delta Lake

`delta_layer.py` записывает clean-слой (5 млн строк) в Delta-таблицу `s3://lake/delta/sales_clean` через библиотеку `deltalake` (delta-rs), затем:

- версия 0: 5 000 000 строк, выручка 41 805 685 343,91 ₽, книги за 2025 год — 284 073 539,36 ₽;
- `UPDATE` цены книг за 2025 год ×1,1: изменено 208 802 строки (перезаписано 4 791 198 строк, ≈1,1 с) → версия 1: книги за 2025 — 312 481 086,21 ₽ (ровно ×1,1), общая выручка 41 834 092 890,76 ₽;
- «путешествие во времени»: чтение версии 0 после обновления возвращает 284 073 539,36 ₽;
- история: версия 0 `WRITE Overwrite`, версия 1 `UPDATE {predicate: "category = 'книги' AND year = 2025"}`.

## Критерии приёмки

- [x] Данные лежат в MinIO по слоям `raw`, `clean`, `curated` (проверено `verify.py`: везде 5 000 000 строк и одинаковая контрольная сумма выручки 41 805 685 343,91; агрегаты curated совпадают с пересчётом по raw CSV).
- [x] Запросы DuckDB читают файлы прямо из MinIO (httpfs + `s3://`, копирования на диск нет).
- [x] Таблица результатов заполнена скриптом `benchmark.py`, замеры повторяемы (фиксированный seed, идемпотентные скрипты).
- [x] Отсечение партиций видно по цифрам Q1 и подтверждено `EXPLAIN ANALYZE` (`Scanning Files: 1/24`, `File Filters: (year = 2026)(month = 3)`).
- [x] Проблема мелких файлов показана и объяснена (дневные партиции: 730 файлов, Q2 в 6,3 раза медленнее).
- [x] Выводы опираются на цифры (`conclusions.md`).

## Ограничения и оговорки

- Замеры выполнены на одном локальном MinIO (`localhost`), кэши тёплые; времена Parquet — десятки миллисекунд, поэтому различия snappy/zstd/партиции по месяцам сопоставимы с шумом, а закономерности подтверждаются планами запросов.
- Официальный образ `minio/minio` в Docker Hub недоступен (24.12.2026) — использован `alpine/minio:RELEASE.2025-10-15T17-29-55Z` с тем же бинарником MinIO.
- Ключи из `.env` локальные, в репозитории только `.env.example`; `.env`, `.venv/`, `data-local/` исключены через `.gitignore`.
