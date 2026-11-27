"""CLI-утилита: приветствует пользователя на трёх языках."""

import argparse
import sys
from typing import List, Optional

GREETINGS = {
    "en": "Hello, {name}!",
    "ru": "Привет, {name}!",
    "es": "¡Hola, {name}!",
}


def greet(name: str, lang: str) -> str:
    """Вернуть приветствие для имени на заданном языке."""
    name = name.strip()
    if not name:
        raise ValueError("Имя не может быть пустым")
    if lang not in GREETINGS:
        raise ValueError(f"Неподдерживаемый язык: {lang}")
    return GREETINGS[lang].format(name=name)


def greet_all(name: str) -> List[str]:
    """Вернуть приветствия на всех поддерживаемых языках."""
    return [greet(name, lang) for lang in GREETINGS]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hello_cli",
        description="Приветствует по имени на английском, русском и испанском.",
    )
    parser.add_argument("name", help="Имя для приветствия")
    parser.add_argument(
        "-l",
        "--lang",
        choices=sorted(GREETINGS),
        help="Вывести приветствие только на одном языке (по умолчанию — на всех)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        lines = [greet(args.name, args.lang)] if args.lang else greet_all(args.name)
    except ValueError as exc:
        parser.error(str(exc))  # печатает ошибку и выходит с кодом 2
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
