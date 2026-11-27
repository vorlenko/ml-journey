# hello_cli

CLI-утилита на `argparse`, которая приветствует пользователя по имени на трёх языках: английском, русском и испанском.

## Требования

- Python 3.9+
- Для тестов — `pytest` (см. `requirements-dev.txt`)

Сама утилита использует только стандартную библиотеку.

## Установка

```bash
cd hello_cli
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

## Использование

```bash
python hello_cli.py <имя> [-l {en,es,ru}]
```

| Аргумент | Описание |
|---|---|
| `name` | Имя для приветствия (обязательный) |
| `-l`, `--lang` | Вывести приветствие только на одном языке: `en`, `ru` или `es`. По умолчанию — на всех трёх |
| `-h`, `--help` | Показать справку |

### Примеры

```bash
$ python hello_cli.py Bob
Hello, Bob!
Привет, Bob!
¡Hola, Bob!

$ python hello_cli.py Bob -l ru
Привет, Bob!

$ python hello_cli.py "Анна Мария" --lang es
¡Hola, Анна Мария!
```

Имя из нескольких слов возьмите в кавычки. Пробелы по краям имени обрезаются.

### Ошибки

При неверном вводе утилита печатает сообщение в stderr и завершается с кодом `2`:

```bash
$ python hello_cli.py Bob -l de
hello_cli: error: argument -l/--lang: invalid choice: 'de' (choose from 'en', 'es', 'ru')

$ python hello_cli.py "  "
hello_cli: error: Имя не может быть пустым
```

## Использование как модуля

```python
from hello_cli import greet, greet_all

greet("Bob", "en")   # 'Hello, Bob!'
greet_all("Bob")     # ['Hello, Bob!', 'Привет, Bob!', '¡Hola, Bob!']
```

## Тесты

```bash
python -m pytest -v
```

Настройки pytest лежат в `pyproject.toml`. Тесты проверяют:

- приветствие на каждом языке и обрезку пробелов в имени;
- ошибки при пустом имени и неизвестном языке;
- вывод CLI на всех языках и с флагами `-l` / `--lang`;
- коды выхода при неверных аргументах;
- запуск скрипта отдельным процессом.

## Как добавить язык

Добавьте строку в словарь `GREETINGS` в `hello_cli.py`:

```python
GREETINGS = {
    "en": "Hello, {name}!",
    "ru": "Привет, {name}!",
    "es": "¡Hola, {name}!",
    "de": "Hallo, {name}!",   # новый язык
}
```

Флаг `--lang` подхватит новый код языка автоматически. Тест `test_greet_all_returns_three_languages` ожидает ровно три языка, поэтому его нужно будет обновить.

## Структура проекта

```
hello_cli/
├── hello_cli.py             # CLI и функции greet / greet_all
├── tests/
│   └── test_hello_cli.py    # тесты pytest
├── pyproject.toml           # настройки pytest
├── requirements-dev.txt     # зависимости для разработки
└── README.md
```
