"""CLI-утилита: сливает N JSON-файлов в один по правилу «последний выигрывает».

Правила слияния (файлы применяются слева направо):
- если оба значения — объекты (dict), они сливаются рекурсивно, ключ за ключом;
- в любом другом случае (числа, строки, списки, null, разные типы)
  значение из более позднего файла целиком заменяет предыдущее.

Только стандартная библиотека.
"""

import argparse
import copy
import json
import sys
from typing import Any, Iterable, List, Optional


class MergeError(Exception):
    """Ошибка чтения или разбора входного файла."""


def merge(base: Any, override: Any) -> Any:
    """Слить два JSON-значения; override имеет приоритет. Аргументы не изменяются."""
    if isinstance(base, dict) and isinstance(override, dict):
        result = {key: copy.deepcopy(value) for key, value in base.items()}
        for key, value in override.items():
            result[key] = merge(result[key], value) if key in result else copy.deepcopy(value)
        return result
    return copy.deepcopy(override)


def merge_all(documents: Iterable[Any]) -> Any:
    """Слить последовательность JSON-значений слева направо."""
    iterator = iter(documents)
    try:
        result = copy.deepcopy(next(iterator))
    except StopIteration:
        raise ValueError("Нужен хотя бы один документ для слияния")
    for document in iterator:
        result = merge(result, document)
    return result


def _reject_constant(name: str) -> None:
    raise ValueError(f"недопустимое значение {name} (нет в стандарте JSON)")


def load_json(path: str) -> Any:
    """Прочитать JSON-файл. utf-8-sig понимает файлы как с BOM, так и без него."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        raise MergeError(f"{path}: файл не найден")
    except IsADirectoryError:
        raise MergeError(f"{path}: это каталог, а не файл")
    except UnicodeDecodeError:
        raise MergeError(f"{path}: файл не в кодировке UTF-8")

    if not text.strip():
        raise MergeError(f"{path}: файл пустой")
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise MergeError(f"{path}: некорректный JSON (строка {exc.lineno}, столбец {exc.colno}): {exc.msg}")
    except ValueError as exc:  # NaN / Infinity из _reject_constant
        raise MergeError(f"{path}: {exc}")


def merge_files(paths: List[str]) -> Any:
    return merge_all(load_json(p) for p in paths)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="json_merger",
        description="Сливает JSON-файлы в один. При конфликте побеждает значение из последнего файла.",
    )
    parser.add_argument("files", nargs="+", help="Входные JSON-файлы в порядке возрастания приоритета")
    parser.add_argument("-o", "--output", help="Куда записать результат (по умолчанию — stdout)")
    parser.add_argument("--indent", type=int, default=2, help="Отступ в выводе (по умолчанию 2; 0 — в одну строку)")
    parser.add_argument("--sort-keys", action="store_true", help="Отсортировать ключи объектов")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.indent < 0:
        parser.error("--indent не может быть отрицательным")

    try:
        result = merge_files(args.files)
    except MergeError as exc:
        parser.error(str(exc))

    text = json.dumps(
        result,
        ensure_ascii=False,
        indent=args.indent or None,
        sort_keys=args.sort_keys,
    )
    if args.output:
        # Все входы уже прочитаны, поэтому -o может совпадать с одним из них
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
