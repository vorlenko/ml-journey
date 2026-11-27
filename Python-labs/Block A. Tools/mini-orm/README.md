# mini-orm

Мини-ORM: тонкий слой над `sqlite3` на основе `dataclasses`, в стиле Active Record.
Модель `User` и методы `save()`, `get()`, `delete()`. Только стандартная библиотека. Python 3.9+.

## Пример

```python
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from mini_orm import Database, Model


@dataclass
class User(Model):
    name: str
    email: str = field(metadata={"unique": True})
    age: Optional[int] = None
    is_active: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


db = Database("app.db")              # или Database() — база в памяти
db.register(User)                    # CREATE TABLE IF NOT EXISTS "users" (...)

ann = User("Ann", "ann@example.com", age=30).save()   # INSERT, ann.id == 1
ann.age = 31
ann.save()                           # UPDATE: у объекта уже есть id

User.get(1)                          # по id -> User или None
User.get(email="ann@example.com")    # по полям (через AND)
User.get(age=None)                   # WHERE age IS NULL

ann.delete()                         # DELETE -> True; ann.id снова None
```

Готовая модель лежит в `models.py`, демонстрация в `demo.py`:

```bash
python demo.py            # база в памяти
python demo.py app.db     # в файл
```

## Как это устроено

- **Схема из аннотаций.** `db.register(Model)` читает поля dataclass и создаёт таблицу.
  Имя таблицы по умолчанию — имя класса во множественном числе (`User` → `users`), его можно
  переопределить через `__tablename__ = "..."`.

  | Python | SQLite |
  |---|---|
  | `int` | `INTEGER` |
  | `float` | `REAL` (принимает и `int`) |
  | `str` | `TEXT` |
  | `bytes` | `BLOB` |
  | `bool` | `INTEGER` (0/1), читается обратно как `bool` |
  | `datetime`, `date` | `TEXT` в ISO 8601, часовой пояс сохраняется |
  | `Optional[X]` | Колонка допускает `NULL`, без `Optional` — `NOT NULL` |
  | `field(metadata={"unique": True})` | `UNIQUE` |

- **`id`.** Это поле объявлено в базовом `Model` с `init=False`, поэтому в конструктор не передаётся,
  а у полей модели могут не быть значений по умолчанию. `save()` для нового объекта делает `INSERT`
  и записывает `id`, для уже сохранённого — `UPDATE`.
- **Проверка типов перед записью.** SQLite почти не проверяет типы и спокойно сохранит строку
  `"тридцать"` в `INTEGER`-колонку. Поэтому `save()` сначала сверяет значения с аннотациями
  и выбрасывает `ORMError` (например, `bool` вместо `int` не пройдёт).
- **Транзакции.** Каждый `save()` и `delete()` выполняется в транзакции. При ошибке (например,
  нарушение `UNIQUE`) изменения откатываются, и у нового объекта `id` остаётся `None`.
- **Защита от SQL-инъекций.** Значения передаются только через параметры `?`. Имена таблиц
  и колонок проверяются регуляркой и берутся в кавычки.

## Ошибки

| Ситуация | Исключение |
|---|---|
| Модель не зарегистрирована, нет `@dataclass`, неподдерживаемый тип поля | `ORMError` |
| Неверный тип значения или `None` в обязательном поле | `ORMError` |
| `get()` без аргументов, неизвестное поле, больше одного совпадения | `ORMError` |
| `delete()` несохранённого объекта, `save()` строки, удалённой кем-то ещё | `ORMError` |
| Нарушение `UNIQUE` / `NOT NULL` на стороне базы | `sqlite3.IntegrityError` |

`get()` возвращает `None`, если ничего не найдено. `delete()` возвращает `False`, если строки
уже нет в базе.

## Ограничения

Это учебный проект, а не замена SQLAlchemy: нет связей между таблицами, миграций (изменение полей
модели не меняет существующую таблицу), выборок списков и сортировки. После удаления последней
строки SQLite может выдать её `id` новой записи, потому что `AUTOINCREMENT` не используется.

## Тесты

```bash
pip install -r requirements-dev.txt
python -m pytest
```

37 тестов: схема (`PRAGMA table_info`), INSERT и UPDATE, откат при `UNIQUE`, проверка типов,
`get` по id, полям, `NULL`, `bool` и `datetime`, `delete` (повторный, устаревший объект,
повторное сохранение), SQL-инъекции в значениях и в имени таблицы, другие модели
(`float`, `bytes`, `date`, `__tablename__`), сохранность данных в файле.
