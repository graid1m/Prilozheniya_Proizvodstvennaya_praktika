"""Построение итогового графика бенчмарка DE-9 по results/results.csv.

Пути из аргументов --results и --out разрешаются относительно текущей
рабочей папки запуска (а не папки скрипта).

Пример запуска из папки проекта:
    python plot_results.py --results results/results.csv --out results/chart.png
"""
import argparse
from pathlib import Path

import matplotlib

# Без интерактивного окна: график только сохраняется в файл.
matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

REQUIRED_COLUMNS = ["variant", "size_mb", "q1_s", "q2_s", "q3_s"]

# Цвета для трёх запросов Q1 / Q2 / Q3.
QUERY_COLORS = {"q1_s": "#4C72B0", "q2_s": "#DD8452", "q3_s": "#55A868"}
QUERY_LABELS = {"q1_s": "Q1", "q2_s": "Q2", "q3_s": "Q3"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Строит график сравнения размеров и времени запросов DE-9."
    )
    parser.add_argument(
        "--results",
        default="results/results.csv",
        help="путь к CSV с результатами бенчмарка (по умолчанию results/results.csv)",
    )
    parser.add_argument(
        "--out",
        default="results/chart.png",
        help="путь для сохранения PNG (по умолчанию results/chart.png)",
    )
    return parser.parse_args()


def load_results(path: Path) -> pd.DataFrame:
    """Читает CSV, проверяет схему и приводит числовые колонки к нужным типам."""
    if not path.is_file():
        raise SystemExit(f"Файл с результатами не найден: {path.resolve()}")

    # Сначала пробуем UTF-8, при ошибке — типичную для Windows cp1251.
    try:
        df = pd.read_csv(path, encoding="utf-8")
    except UnicodeDecodeError:
        df = pd.read_csv(path, encoding="cp1251")

    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise SystemExit(
            f"В файле {path} нет обязательных колонок: {', '.join(missing)}"
        )
    if df.empty:
        raise SystemExit(f"Файл с результатами пуст: {path}")

    df = df.copy()
    df["variant"] = df["variant"].astype(str).str.strip()

    for col in ["size_mb", "q1_s", "q2_s", "q3_s"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
        bad = df[df[col].isna()]
        if not bad.empty:
            variants = ", ".join(bad["variant"].tolist())
            raise SystemExit(f"Некорректные значения в колонке {col}: {variants}")

    # Логарифмическая шкала времени не допускает нулей и отрицательных значений.
    for col in ["q1_s", "q2_s", "q3_s"]:
        if (df[col] <= 0).any():
            raise SystemExit(
                f"Колонка {col} должна содержать положительные значения (шкала логарифмическая)"
            )
    return df


def wrap_label(name: str) -> str:
    """Переносит длинные названия вариантов перед «+ партиции ...» на вторую строку."""
    if len(name) > 24 and " + " in name:
        head, tail = name.split(" + ", 1)
        return f"{head}\n+ {tail}"
    return name


def format_mb(value: float) -> str:
    """Компактная подпись размера в МБ."""
    if value >= 100:
        return f"{value:.0f} МБ"
    if value >= 10:
        return f"{value:.1f} МБ"
    return f"{value:.2f} МБ"


def format_seconds(value: float) -> str:
    """Компактная подпись времени в секундах."""
    if value >= 10:
        return f"{value:.1f}"
    return f"{value:.2f}"


def plot_size(ax: plt.Axes, df: pd.DataFrame) -> None:
    """Подграфик 1: горизонтальные бары размера набора данных в МБ."""
    labels = [wrap_label(v) for v in df["variant"]]
    # Инвертируем ось, чтобы первая строка CSV была сверху.
    y = np.arange(len(df))[::-1]
    values = df["size_mb"].to_numpy(dtype=float)

    ax.barh(y, values, height=0.6, color="#7AA6C2", edgecolor="#3D5A6C", linewidth=0.8)
    ax.set_yticks(y, labels, fontsize=9)

    top = values.max() if len(values) else 1.0
    # Запас справа, чтобы подписи значений не упирались в край.
    ax.set_xlim(0, top * 1.22)
    for yi, value in zip(y, values):
        ax.text(
            value + top * 0.015,
            yi,
            format_mb(value),
            va="center",
            ha="left",
            fontsize=8.5,
            color="#1F2D3A",
        )

    ax.set_xlabel("Размер, МБ", fontsize=10)
    ax.set_title("Размер набора данных по вариантам", fontsize=12, pad=8)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)


def plot_time(ax: plt.Axes, df: pd.DataFrame) -> None:
    """Подграфик 2: сгруппированные столбцы медиан времени Q1–Q3, лог-шкала."""
    x = np.arange(len(df))
    group_width = 0.78
    bar_width = group_width / 3
    offsets = {"q1_s": -bar_width, "q2_s": 0.0, "q3_s": bar_width}

    max_value = 0.0
    for col in ["q1_s", "q2_s", "q3_s"]:
        values = df[col].to_numpy(dtype=float)
        max_value = max(max_value, float(values.max()))
        positions = x + offsets[col]
        ax.bar(
            positions,
            values,
            width=bar_width * 0.92,
            color=QUERY_COLORS[col],
            edgecolor="#333333",
            linewidth=0.4,
            label=QUERY_LABELS[col],
        )
        for px, value in zip(positions, values):
            ax.text(
                px,
                value * 1.12,
                format_seconds(value),
                ha="center",
                va="bottom",
                fontsize=6.8,
                rotation=90,
                color="#1F2D3A",
            )

    ax.set_yscale("log")
    # Запас сверху на повёрнутые подписи значений.
    ax.set_ylim(top=max_value * 4.0)

    labels = [wrap_label(v) for v in df["variant"]]
    ax.set_xticks(x, labels, fontsize=8.5)
    ax.set_ylabel("Медианное время, с (логарифмическая шкала)", fontsize=10)
    ax.set_title(
        "Медианное время выполнения запросов Q1, Q2, Q3 (логарифмическая шкала)",
        fontsize=12,
        pad=8,
    )
    ax.grid(axis="y", which="major", linestyle="--", alpha=0.4)
    ax.grid(axis="y", which="minor", linestyle=":", alpha=0.2)
    ax.set_axisbelow(True)
    ax.legend(title="Запрос", fontsize=9, title_fontsize=9, loc="upper left", framealpha=0.9)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)


def build_chart(df: pd.DataFrame, out_path: Path) -> Path:
    """Собирает фигуру из двух подграфиков и сохраняет PNG."""
    fig, (ax_size, ax_time) = plt.subplots(
        2, 1, figsize=(14, 10.5), gridspec_kw={"height_ratios": [1, 1.25]}
    )
    fig.suptitle(
        "Озеро данных DE-9: сравнение форматов хранения (CSV и Parquet)",
        fontsize=15,
        fontweight="bold",
        y=0.98,
    )

    plot_size(ax_size, df)
    plot_time(ax_time, df)
    fig.tight_layout(rect=(0, 0, 1, 0.955))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return out_path.resolve()


def main() -> None:
    args = parse_args()
    results_path = Path(args.results)
    out_path = Path(args.out)

    df = load_results(results_path)
    saved = build_chart(df, out_path)
    print(f"График сохранён: {saved}")


if __name__ == "__main__":
    main()
