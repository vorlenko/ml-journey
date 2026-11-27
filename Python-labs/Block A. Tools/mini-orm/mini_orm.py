"""Мини-ORM: тонкий слой над sqlite3 на основе dataclasses (Active Record).

    from dataclasses import dataclass, field
    from mini_orm import Database, Model

    @dataclass
    class User(Model):
        name: str
        email: str = field(metadata={"unique": True})
        age: Optional[int] = None

    db = Database("app.db")
    db.register(User)                 # CREATE TABLE IF NOT EXISTS users (...)
    ann = User("Ann", "ann@example.com").save()   # INSERT, ann.id = 1
    ann.age = 30; ann.save()          # UPDATE
    User.get(1)                       # по id
    User.get(email="ann@example.com") # по полям
    ann.delete()                      # DELETE

Колонки и их типы берутся из аннотаций полей dataclass:

    int -> INTEGER   float -> REAL    str -> TEXT     bytes -> BLOB
    bool -> INTEGER (0/1)   datetime, date -> TEXT (ISO 8601)
    Optional[X] -> колонка допускает NULL, иначе NOT NULL

Значения всегда передаются в SQL через параметры `?`, а имена таблиц и
колонок проверяются, поэтому SQL-инъекции невозможны.

Только стандартная библиотека.
"""

import dataclasses
import re
import sqlite3
import typing
from datetime import date, datetime
from typing import Any, ClassVar, Dict, List, Optional, Tuple, Type, TypeVar, Union

__all__ = ["Database", "Model", "ORMError"]

SQL_TYPES: Dict[type, str] = {
    int: "INTEGER",
    float: "REAL",
    str: "TEXT",
    bytes: "BLOB",
    bool: "INTEGER",
    datetime: "TEXT",
    date: "TEXT",
}
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

M = TypeVar("M", bound="Model")


class ORMError(Exception):
    """Неправильное использование ORM: модель не зарегистрирована, неизвестное поле и т. п.
    Ошибки самой базы (например, нарушение UNIQUE) приходят как sqlite3.IntegrityError."""


@dataclasses.dataclass(frozen=True)
class Column:
    name: str
    py_type: type
    nullable: bool
    unique: bool = False
    primary_key: bool = False

    @property
    def sql_type(self) -> str:
        return SQL_TYPES[self.py_type]

    def ddl(self) -> str:
        if self.primary_key:
            return f"{quote(self.name)} INTEGER PRIMARY KEY"
        parts = [quote(self.name), self.sql_type]
        if not self.nullable:
            parts.append("NOT NULL")
        if self.unique:
            parts.append("UNIQUE")
        return " ".join(parts)


def quote(identifier: str) -> str:
    """Безопасно экранировать имя таблицы или колонки."""
    if not IDENTIFIER_RE.match(identifier):
        raise ORMError(f"Недопустимое имя для SQL: {identifier!r}")
    return f'"{identifier}"'


def _unwrap_optional(tp: Any) -> Tuple[Any, bool]:
    """Optional[int] -> (int, True); int -> (int, False)."""
    if typing.get_origin(tp) is Union:
        args = typing.get_args(tp)
        non_none = [a for a in args if a is not type(None)]
        if len(non_none) == 1 and len(args) == 2:
            return non_none[0], True
        raise ORMError(f"Поддерживается только Optional[X], а не {tp}")
    return tp, False


# --- преобразование значений Python <-> SQLite ---------------------------------


def _to_db(col: Column, value: Any) -> Any:
    if value is None:
        return None
    if col.py_type is bool:
        return int(value)
    if col.py_type in (datetime, date):
        return value.isoformat()
    return value


def _from_db(col: Column, value: Any) -> Any:
    if value is None:
        return None
    if col.py_type is bool:
        return bool(value)
    if col.py_type is datetime:
        return datetime.fromisoformat(value)
    if col.py_type is date:
        return date.fromisoformat(value)
    if col.py_type is float:
        return float(value)
    return value


def _check_value(model: str, col: Column, value: Any) -> None:
    """Проверить тип до записи: SQLite сам типы почти не проверяет и сохранит
    строку в INTEGER-колонку без ошибки."""
    if value is None:
        if not col.nullable:
            raise ORMError(f"{model}.{col.name} не может быть None")
        return
    expected = col.py_type
    if expected is bool:
        ok = isinstance(value, bool)
    elif expected is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif expected is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif expected is date:
        ok = isinstance(value, date) and not isinstance(value, datetime)
    else:
        ok = isinstance(value, expected)
    if not ok:
        raise ORMError(
            f"{model}.{col.name}: ожидался {expected.__name__}, получен {type(value).__name__} ({value!r})"
        )


# --- Database -----------------------------------------------------------------


class Database:
    """Подключение к SQLite. Модели нужно зарегистрировать через register()."""

    def __init__(self, path: str = ":memory:"):
        self.path = path
        self.conn = sqlite3.connect(path)

    def register(self, *models: Type["Model"]) -> None:
        """Создать таблицы (если их ещё нет) и привязать модели к этой базе."""
        for model in models:
            columns = model._columns()
            ddl = ", ".join(c.ddl() for c in columns)
            with self.conn:
                self.conn.execute(f"CREATE TABLE IF NOT EXISTS {quote(model.table_name())} ({ddl})")
            model._db = self

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


# --- Model --------------------------------------------------------------------

_COLUMNS_CACHE: Dict[type, List[Column]] = {}


@dataclasses.dataclass
class Model:
    """Базовый класс моделей. Наследник должен быть помечен @dataclass.

    Поле id заполняется базой при первом save(). В конструктор оно не
    передаётся (init=False), поэтому у полей наследника могут не быть
    значений по умолчанию.
    """

    id: Optional[int] = dataclasses.field(default=None, init=False)

    __tablename__: ClassVar[Optional[str]] = None
    _db: ClassVar[Optional[Database]] = None

    # --- метаданные ---

    @classmethod
    def table_name(cls) -> str:
        return cls.__tablename__ or cls.__name__.lower() + "s"

    @classmethod
    def _columns(cls) -> List[Column]:
        if cls in _COLUMNS_CACHE:
            return _COLUMNS_CACHE[cls]
        if cls is Model or not dataclasses.is_dataclass(cls) or "__dataclass_fields__" not in cls.__dict__:
            raise ORMError(f"{cls.__name__} должна быть помечена @dataclass и наследовать Model")

        hints = typing.get_type_hints(cls)  # работает и с `from __future__ import annotations`
        columns = []
        for f in dataclasses.fields(cls):
            py_type, nullable = _unwrap_optional(hints[f.name])
            if py_type not in SQL_TYPES:
                raise ORMError(f"{cls.__name__}.{f.name}: тип {py_type} не поддерживается")
            quote(f.name)  # проверить имя заранее
            columns.append(
                Column(
                    name=f.name,
                    py_type=py_type,
                    nullable=nullable,
                    unique=bool(f.metadata.get("unique")),
                    primary_key=f.name == "id",
                )
            )
        _COLUMNS_CACHE[cls] = columns
        return columns

    @classmethod
    def _database(cls) -> Database:
        if cls._db is None:
            raise ORMError(f"Модель {cls.__name__} не зарегистрирована: вызовите db.register({cls.__name__})")
        return cls._db

    @classmethod
    def _from_row(cls: Type[M], row: tuple) -> M:
        columns = cls._columns()
        values = {c.name: _from_db(c, v) for c, v in zip(columns, row)}
        init_fields = {f.name for f in dataclasses.fields(cls) if f.init}
        obj = cls(**{k: v for k, v in values.items() if k in init_fields})
        for name, value in values.items():
            if name not in init_fields:
                setattr(obj, name, value)
        return obj

    # --- CRUD ---

    def save(self: M) -> M:
        """INSERT для нового объекта (id is None), иначе UPDATE. Возвращает self."""
        cls = type(self)
        db = cls._database()
        columns = [c for c in cls._columns() if not c.primary_key]
        for c in columns:
            _check_value(cls.__name__, c, getattr(self, c.name))
        values = [_to_db(c, getattr(self, c.name)) for c in columns]
        table = quote(cls.table_name())

        with db.conn:  # транзакция: при ошибке изменения откатываются
            if self.id is None:
                names = ", ".join(quote(c.name) for c in columns)
                marks = ", ".join("?" for _ in columns)
                cur = db.conn.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", values)
                self.id = cur.lastrowid
            else:
                assignments = ", ".join(f"{quote(c.name)} = ?" for c in columns)
                cur = db.conn.execute(f'UPDATE {table} SET {assignments} WHERE "id" = ?', [*values, self.id])
                if cur.rowcount == 0:
                    raise ORMError(f"{cls.__name__} с id={self.id} не найден в базе (удалён?)")
        return self

    @classmethod
    def get(cls: Type[M], id: Optional[int] = None, **filters: Any) -> Optional[M]:
        """Найти один объект по id и/или по равенству полей. None, если не найден.
        Если условию соответствует больше одной строки, возникает ORMError."""
        if id is not None:
            filters = {"id": id, **filters}
        if not filters:
            raise ORMError("get() требует id или хотя бы один фильтр, например get(email=...)")

        columns = {c.name: c for c in cls._columns()}
        conditions, params = [], []
        for name, value in filters.items():
            if name not in columns:
                raise ORMError(f"У {cls.__name__} нет поля {name!r}")
            if value is None:
                conditions.append(f"{quote(name)} IS NULL")
            else:
                conditions.append(f"{quote(name)} = ?")
                params.append(_to_db(columns[name], value))

        names = ", ".join(quote(c) for c in columns)
        sql = f"SELECT {names} FROM {quote(cls.table_name())} WHERE {' AND '.join(conditions)} LIMIT 2"
        rows = cls._database().conn.execute(sql, params).fetchall()
        if len(rows) > 1:
            raise ORMError(f"get() нашёл больше одного {cls.__name__} для {filters}")
        return cls._from_row(rows[0]) if rows else None

    def delete(self) -> bool:
        """Удалить строку из базы. После удаления id становится None, и
        объект можно снова сохранить как новый. Возвращает True, если строка была."""
        if self.id is None:
            raise ORMError(f"{type(self).__name__} ещё не сохранён, удалять нечего")
        db = type(self)._database()
        with db.conn:
            cur = db.conn.execute(f'DELETE FROM {quote(type(self).table_name())} WHERE "id" = ?', [self.id])
        self.id = None
        return cur.rowcount == 1
