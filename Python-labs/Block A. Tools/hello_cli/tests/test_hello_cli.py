import subprocess
import sys
from pathlib import Path

import pytest

from hello_cli import GREETINGS, greet, greet_all, main

SCRIPT = Path(__file__).resolve().parent.parent / "hello_cli.py"


@pytest.mark.parametrize(
    "lang, expected",
    [
        ("en", "Hello, Анна!"),
        ("ru", "Привет, Анна!"),
        ("es", "¡Hola, Анна!"),
    ],
)
def test_greet_each_language(lang, expected):
    assert greet("Анна", lang) == expected


def test_greet_strips_whitespace():
    assert greet("  Bob  ", "en") == "Hello, Bob!"


@pytest.mark.parametrize("name", ["", "   "])
def test_greet_empty_name_raises(name):
    with pytest.raises(ValueError, match="пуст"):
        greet(name, "en")


def test_greet_unknown_language_raises():
    with pytest.raises(ValueError, match="язык"):
        greet("Bob", "de")


def test_greet_all_returns_three_languages():
    result = greet_all("Bob")
    assert len(result) == len(GREETINGS) == 3
    assert result == ["Hello, Bob!", "Привет, Bob!", "¡Hola, Bob!"]


def test_main_prints_all_greetings(capsys):
    assert main(["Bob"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == ["Hello, Bob!", "Привет, Bob!", "¡Hola, Bob!"]


@pytest.mark.parametrize("flag", ["-l", "--lang"])
def test_main_single_language(capsys, flag):
    assert main(["Bob", flag, "ru"]) == 0
    assert capsys.readouterr().out == "Привет, Bob!\n"


def test_main_invalid_language_exits(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["Bob", "--lang", "de"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_main_missing_name_exits(capsys):
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_main_empty_name_exits(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["  "])
    assert exc.value.code == 2
    assert "пуст" in capsys.readouterr().err


def test_cli_subprocess():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "Мир"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert result.stdout.splitlines() == ["Hello, Мир!", "Привет, Мир!", "¡Hola, Мир!"]
