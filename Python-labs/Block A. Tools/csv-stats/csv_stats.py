"""CLI-утилита: читает CSV и выводит статистику по колонкам.

Для каждой колонки: тип (int / float / str), число пропусков,
минимум, максимум и среднее (для числовых колонок).
Только стандартная библиотека, без pandas.
"""

import argparse
import csv
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional, Union

# Значения, которые считаются пропуском (сравнение без учёта регистра и пробелов)
MISSING_VALUES = {"", "na", "n/a", "nan", "null", "none", "?"}

Number = Union[int, float]


@dataclass
class ColumnStats:
    name: str
    dtype: str  # "int", "float", "str" или "empty" (все значения пропущены)
    count: int  # непустых значений
    missing: int
    minimum: Optional[Number] = None
    maximum: Optional[Number] = None
    mean: Optional[float] = None
    unique: Optional[int] = None  # число уникальных значений (для str)
    top: Optional[str] = None  # самое частое значение (для str)


def is_missing(value: str) -> bool:
    return value.strip().lower() in MISSING_VALUES


def parse_number(value: str) -> Optional[Number]:
    """Преобразовать строку в int или float; вернуть None, если это не число."""
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        pass
    try:
        number = float(value)
    except ValueError:
        return None
    # "inf" и "nan" формально парсятся float(), но для статистики это не числа
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def column_stats(name: str, values: Sequence[str]) -> ColumnStats:
    """Посчитать статистику по одной колонке (значения — сырые строки из CSV)."""
    present = [v.strip() for v in values if not is_missing(v)]
    missing = len(values) - len(present)

    if not present:
        return ColumnStats(name, "empty", 0, missing)

    numbers = [parse_number(v) for v in present]
    if all(n is not None for n in numbers):
        dtype = "int" if all(isinstance(n, int) for n in numbers) else "float"
        return ColumnStats(
            name,
            dtype,
            count=len(numbers),
            missing=missing,
            minimum=min(numbers),
            maximum=max(numbers),
            mean=sum(numbers) / len(numbers),
        )

    counts: dict[str, int] = {}
    for v in present:
        counts[v] = counts.get(v, 0) + 1
    top = max(counts, key=counts.get)
    return ColumnStats(
        name,
        "str",
        count=len(present),
        missing=missing,
        unique=len(counts),
        top=top,
    )


def read_columns(path: str, delimiter: str = ",", encoding: str = "utf-8") -> dict[str, list[str]]:
    """Прочитать CSV с заголовком и вернуть {имя колонки: список значений}."""
    with open(path, newline="", encoding=encoding) as f:
        reader = csv.reader(f, delimiter=delimiter)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError(f"Файл пустой: {path}") from None

        names = [h.strip() or f"column_{i + 1}" for i, h in enumerate(header)]
        columns: dict[str, list[str]] = {n: [] for n in names}
        if len(columns) != len(names):
            raise ValueError("В заголовке есть повторяющиеся имена колонок")

        for row in reader:
            if not row:  # пропускаем полностью пустые строки
                continue
            # короткие строки дополняем пропусками, лишние поля отбрасываем
            row = row + [""] * (len(names) - len(row))
            for name, value in zip(names, row):
                columns[name].append(value)
    return columns


def compute_stats(columns: dict[str, list[str]]) -> list[ColumnStats]:
    return [column_stats(name, values) for name, values in columns.items()]


def _fmt(value: Optional[Number]) -> str:
    if value is None:
        return "—"
    if isinstance(value, int):
        return str(value)
    return f"{value:.4g}" if abs(value) >= 1e6 else f"{value:.4f}".rstrip("0").rstrip(".")


def format_table(stats: list[ColumnStats], total_rows: int) -> str:
    headers = ["column", "type", "count", "missing", "min", "max", "mean", "unique", "top"]
    rows = []
    for s in stats:
        pct = f"{s.missing} ({s.missing / total_rows:.1%})" if total_rows else "0"
        rows.append(
            [
                s.name,
                s.dtype,
                str(s.count),
                pct,
                _fmt(s.minimum),
                _fmt(s.maximum),
                _fmt(s.mean),
                "—" if s.unique is None else str(s.unique),
                "—" if s.top is None else s.top,
            ]
        )

    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]
    numeric_cols = {2, 3, 4, 5, 6, 7}

    def line(cells: list[str]) -> str:
        return "  ".join(
            c.rjust(w) if i in numeric_cols else c.ljust(w) for i, (c, w) in enumerate(zip(cells, widths))
        ).rstrip()

    out = [line(headers), line(["-" * w for w in widths])]
    out.extend(line(r) for r in rows)
    return "\n".join(out)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csv_stats",
        description="Статистика по колонкам CSV: тип, пропуски, мин/макс/среднее.",
    )
    parser.add_argument("path", help="Путь к CSV-файлу (первая строка — заголовок)")
    parser.add_argument("-d", "--delimiter", default=",", help="Разделитель полей (по умолчанию ',')")
    parser.add_argument("-e", "--encoding", default="utf-8", help="Кодировка файла (по умолчанию utf-8)")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if len(args.delimiter) != 1:
        parser.error("Разделитель должен быть одним символом")
    try:
        columns = read_columns(args.path, args.delimiter, args.encoding)
    except FileNotFoundError:
        parser.error(f"Файл не найден: {args.path}")
    except (ValueError, UnicodeDecodeError, csv.Error) as exc:
        parser.error(str(exc))

    total_rows = len(next(iter(columns.values()), []))
    print(f"Файл: {args.path}")
    print(f"Строк: {total_rows}, колонок: {len(columns)}\n")
    print(format_table(compute_stats(columns), total_rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
