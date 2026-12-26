"""Заполнение сопроводительных документов производственной практики (Минасян А. Д.).

Исходник: шаблон с рабочего стола (не изменяется). Результат: заполненная копия
в папке чата. Скрипт заполняет:
  - таблицу «Виды и объём работ» индивидуального задания (4 строки, 36 часов);
  - дневник практики (даты 22.12–28.12.2026, описание работ по этапам);
  - аттестационный лист (компетенции ПМ.01, виды работ, качество);
  - даты выдачи задания и сдачи отчёта, Ф.И.О. руководителей в подписях;
  - исправляет код специальности 09.07.02 -> 09.02.07 и инициалы руководителей
    на титульном листе (В. В. Олейник, Д. А. Трофимов).
"""
import copy
import re
import shutil
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SRC = Path(r"C:\Users\хуавей\OneDrive\Рабочий стол\Производственная_Практика\Минасян_Производственная_практика_СОПРОВОДИТЕЛЬНЫЕ_ДОКУМЕНТЫ (2).docx")
DST = Path(__file__).resolve().parent / "Минасян_Производственная_практика_СОПРОВОДИТЕЛЬНЫЕ_ДОКУМЕНТЫ_заполненные.docx"

# --- содержание ---
WORKS = [
    ("1",
     "Инструктаж по охране труда и технике безопасности на рабочем месте. Анализ предметной области, сбор и анализ требований к информационной системе (озеру данных), обоснование выбора технологий (ПМ.01, ОК 01, ОК 02, ОК 05)",
     "6"),
    ("2",
     "Проектирование архитектуры информационной системы: слои raw, clean, curated, схема набора данных; развёртывание MinIO в Docker Compose и разработка генератора данных, формирование слоя raw (ПК 1.1, ПК 1.2, ОК 03)",
     "10"),
    ("3",
     "Разработка модулей преобразования данных (слои clean и curated), организация запросов к хранилищу через DuckDB httpfs, тестирование и замеры производительности (ПК 1.5, ПК 1.6, ПК 1.7)",
     "12"),
    ("4",
     "Оформление технической документации (README, отчёт по практике, приложения), анализ результатов и защита работы (ПК 1.3, ПК 1.4, ПК 1.8, ОК 09)",
     "8"),
]

DIARY = [
    ("22.12.2026",
     "Вводный инструктаж по охране труда и технике безопасности. Анализ предметной области, сбор требований к озеру данных. (6 ч)"),
    ("23.12.2026",
     "Проектирование архитектуры озера данных (слои raw, clean, curated). Развёртывание MinIO в Docker Compose, генерация слоя raw. (10 ч)"),
    ("24.12.2026",
     "Разработка модулей convert.py и curated.py (Parquet, партиции), запросы DuckDB httpfs, замеры и проверка корректности данных. (12 ч)"),
    ("25.12–28.12.2026",
     "Оформление документации: README, выводы, отчёт по практике и приложения; защита результатов практики. (8 ч)"),
]

ATTEST = [
    ("ПК 1.1. Собирать данные для анализа использования и функционирования информационной системы, участвовать в составлении отчета, принимать участие в разработке и реализации предложений по развитию информационной системы.",
     "Анализ предметной области, сбор данных о продажах для аналитической обработки; участие в составлении отчёта по результатам практики.",
     "отлично"),
    ("ПК 1.2. Взаимодействовать со специалистами смежного профиля при разработке методов, средств и технологий применения объектов профессиональной деятельности.",
     "Проектирование архитектуры озера данных (MinIO, Parquet, DuckDB), обоснование выбора технологий и форматов хранения.",
     "отлично"),
    ("ПК 1.3. Разрабатывать и оформлять техническую документацию на эксплуатацию информационной системы. ПК 1.4. Разрабатывать и оформлять техническую документацию на модификацию информационной системы. ПК 1.8. Разрабатывать инструкции по эксплуатации информационной системы.",
     "Разработка README, инструкций по запуску и оформление отчёта по практике; подготовка приложений с листингами.",
     "отлично"),
    ("ПК 1.5. Производить модификацию отдельных модулей информационной системы в соответствии с рабочим заданием, планировать мероприятия по их тестированию. ПК 1.6. Разрабатывать тестовые наборы и тестовые сценарии для тестирования программного обеспечения. ПК 1.7. Проводить тестирование компонентов программного обеспечения.",
     "Разработка модулей обработки данных, тестовых сценариев verify.py, проведение тестирования и замеров производительности Q1–Q3.",
     "отлично"),
]


def set_cell_text(cell, text, align=None):
    """Пишет текст в первую пустую ячейку, наследуя шрифт из rPr абзаца."""
    p = cell.paragraphs[0]
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    run = p.add_run(text)
    pPr = p._p.pPr
    rpr = pPr.find(qn("w:rPr")) if pPr is not None else None
    if rpr is not None:
        run._r.insert(0, copy.deepcopy(rpr))
    if align is not None:
        p.alignment = align


def replace_in_runs(paragraph, old, new):
    done = 0
    for r in paragraph.runs:
        if old in r.text:
            r.text = r.text.replace(old, new)
            done += 1
    return done


def iter_all_paragraphs(doc):
    for par in doc.paragraphs:
        yield par
    for t in doc.tables:
        for row in t.rows:
            for c in row.cells:
                for par in c.paragraphs:
                    yield par
                for nt in c.tables:
                    for row2 in nt.rows:
                        for c2 in row2.cells:
                            for par in c2.paragraphs:
                                yield par


PAGE_TEXT_W = 9355  # ширина текста страницы в twip (A4, поля 30/15 мм)


def _set_tbl_width(tblPr, width):
    tblW = tblPr.find(qn("w:tblW"))
    if tblW is not None:
        tblW.set(qn("w:w"), str(width))
        tblW.set(qn("w:type"), "dxa")
    layout = tblPr.find(qn("w:tblLayout"))
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        tblPr.append(layout)
    layout.set(qn("w:type"), "fixed")


def fix_table_width(tbl, col_widths):
    """Жёстко задаёт ширину таблицы и её столбцов (в twip), чтобы таблица не вылезала за поля."""
    total = sum(col_widths)
    _set_tbl_width(tbl.tblPr, total)
    grid = tbl.tblGrid
    gcols = grid.findall(qn("w:gridCol"))
    for gc, w in zip(gcols, col_widths):
        gc.set(qn("w:w"), str(w))
    for tr in tbl.tr_lst:
        tcs = tr.findall(qn("w:tc"))
        for tc, w in zip(tcs, col_widths):
            tcW = tc.tcPr.find(qn("w:tcW"))
            if tcW is not None:
                tcW.set(qn("w:w"), str(w))
                tcW.set(qn("w:type"), "dxa")


def collapse_wrapper_table(tbl, width=PAGE_TEXT_W):
    """Оставляет в таблице-обёртке один столбец: пустые лишние столбцы удаляются."""
    _set_tbl_width(tbl.tblPr, width)
    grid = tbl.tblGrid
    gcols = grid.findall(qn("w:gridCol"))
    for gc in gcols[1:]:
        grid.remove(gc)
    gcols[0].set(qn("w:w"), str(width))
    for tr in tbl.tr_lst:
        tcs = tr.findall(qn("w:tc"))
        for tc in tcs[1:]:
            tr.remove(tc)
        tcW = tcs[0].tcPr.find(qn("w:tcW"))
        if tcW is not None:
            tcW.set(qn("w:w"), str(width))
            tcW.set(qn("w:type"), "dxa")


def main():
    shutil.copyfile(SRC, DST)
    doc = Document(str(DST))

    # --- таблица индивидуального задания ---
    t = doc.tables[3]
    assert len(t.rows) == 5, "таблица видов работ изменилась"
    for i, (num, work, hours) in enumerate(WORKS, start=1):
        set_cell_text(t.rows[i].cells[0], num, WD_ALIGN_PARAGRAPH.CENTER)
        set_cell_text(t.rows[i].cells[1], work, WD_ALIGN_PARAGRAPH.LEFT)
        set_cell_text(t.rows[i].cells[2], hours, WD_ALIGN_PARAGRAPH.CENTER)

    # --- дневник практики (вложенная таблица) ---
    diary = doc.tables[5].rows[1].cells[0].tables[0]
    assert len(diary.rows) == 5, "таблица дневника изменилась"
    for i, (date, desc) in enumerate(DIARY, start=1):
        set_cell_text(diary.rows[i].cells[0], date, WD_ALIGN_PARAGRAPH.CENTER)
        set_cell_text(diary.rows[i].cells[1], desc, WD_ALIGN_PARAGRAPH.LEFT)

    # --- аттестационный лист (вложенная таблица) ---
    attest = doc.tables[7].rows[1].cells[0].tables[0]
    assert len(attest.rows) == 5, "таблица аттестационного листа изменилась"
    for i, (code, works, quality) in enumerate(ATTEST, start=1):
        set_cell_text(attest.rows[i].cells[0], code, WD_ALIGN_PARAGRAPH.LEFT)
        set_cell_text(attest.rows[i].cells[1], works, WD_ALIGN_PARAGRAPH.LEFT)
        set_cell_text(attest.rows[i].cells[2], quality, WD_ALIGN_PARAGRAPH.CENTER)

    # --- даты задания ---
    for par in doc.paragraphs:
        txt = par.text
        if txt.startswith("Дата выдачи задания"):
            replace_in_runs(par, "«____» ____________ 20___ г.", "«22» декабря 2026 г.")
        elif txt.startswith("Срок сдачи отчета по практике"):
            replace_in_runs(par, "«____» _________20___ г.", "«28» декабря 2026 г.")
        elif txt.startswith("Оценка за практику"):
            replace_in_runs(par, "Оценка за практику _____________________________",
                            "Оценка за практику отлично")
        elif txt.startswith("Компетенции освоены на"):
            # runs: ["Компетенции освоены на _", " _____________________________"(подчёркнуто), ...]
            if par.runs and par.runs[0].text.endswith("_"):
                par.runs[0].text = par.runs[0].text[:-1]
            for r in par.runs[1:]:
                if "_" in r.text and not r.text.replace("_", "").strip():
                    r.text = "продвинутом"
                    break

    # --- Ф.И.О. руководителей на титульном листе (инициалы разбиты на runs) ---
    for pi in (26, 32):
        par = doc.paragraphs[pi]
        if par.text.startswith("Руководитель практики от предприятия"):
            for r in par.runs:
                if r.text == "О":
                    r.text = "В"
                elif r.text == ". В. Владимирович":
                    r.text = ". В. Олейник"
        elif par.text.startswith("Руководитель практики от колледжа"):
            for r in par.runs:
                if r.text == "Т":
                    r.text = "Д"
                elif r.text == ". Д. Алексеевич":
                    r.text = ". А. Трофимов"

    for ti, fio in ((4, "Д. А. Трофимов"), (6, "В. В. Олейник"), (8, "Д. А. Трофимов")):
        tbl = doc.tables[ti]
        cell = tbl.rows[0].cells[len(tbl.rows[0].cells) - 1]
        for par in cell.paragraphs:
            if par.text.strip() == "Ф.И.О.":
                replace_in_runs(par, "Ф.И.О.", fio)

    # --- код специальности 09.07.02 -> 09.02.07 ---
    fixed = 0
    for par in iter_all_paragraphs(doc):
        fixed += replace_in_runs(par, "09.07.02", "09.02.07")

    # --- ширины таблиц: убираем выход за поля страницы ---
    # Обёртки дневника и аттестационного листа (таблицы 5 и 7) имеют ширину 15452 twip
    # из-за трёх пустых столбцов — сворачиваем их в один столбец по ширине текста.
    for ti in (5, 7):
        collapse_wrapper_table(doc.tables[ti]._tbl)
    diary_tbl = doc.tables[5].rows[1].cells[0].tables[0]
    fix_table_width(diary_tbl._tbl, [1600, 4500, 1000, 2000])   # 9100 twip
    attest_tbl = doc.tables[7].rows[1].cells[0].tables[0]
    fix_table_width(attest_tbl._tbl, [2900, 3600, 2600])        # 9100 twip
    # Таблицы 4 и 6 чуть шире текста (9402) — приводим к 9355
    for ti in (4, 6):
        fix_table_width(doc.tables[ti]._tbl, [5665, 1701, 1989])

    doc.save(str(DST))
    print("исправлено вхождений 09.07.02:", fixed)
    print("сохранено:", DST)


if __name__ == "__main__":
    main()
