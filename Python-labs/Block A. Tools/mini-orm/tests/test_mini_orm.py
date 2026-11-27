import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional, Union

import pytest

from mini_orm import Database, Model, ORMError
from models import User


@pytest.fixture
def db():
    database = Database(":memory:")
    database.register(User)
    yield database
    database.close()
    User._db = None  # не тащить привязку в следующий тест


def raw(db, sql, *params):
    return db.conn.execute(sql, params).fetchall()


# --- схема --------------------------------------------------------------------


def test_register_creates_table_with_types_and_constraints(db):
    columns = {row[1]: row for row in raw(db, 'PRAGMA table_info("users")')}
    # (cid, name, type, notnull, default, pk)
    assert columns["id"][2:] == ("INTEGER", 0, None, 1)
    assert columns["name"][2:4] == ("TEXT", 1)
    assert columns["age"][2:4] == ("INTEGER", 0)  # Optional -> NULL разрешён
    assert columns["is_active"][2] == "INTEGER"
    assert columns["created_at"][2] == "TEXT"
    indexes = raw(db, 'PRAGMA index_list("users")')
    assert any(idx[2] == 1 for idx in indexes)  # UNIQUE на email


def test_register_twice_is_safe(db):
    User("Ann", "a@x.io").save()
    db.register(User)  # CREATE TABLE IF NOT EXISTS: данные не теряются
    assert User.get(email="a@x.io") is not None


def test_data_persists_in_file(tmp_path):
    path = str(tmp_path / "app.db")
    with Database(path) as first:
        first.register(User)
        uid = User("Ann", "a@x.io", age=30).save().id
    with Database(path) as second:
        second.register(User)
        assert User.get(uid).age == 30
    User._db = None


# --- save ---------------------------------------------------------------------


def test_save_inserts_and_assigns_id(db):
    ann = User("Ann", "a@x.io", age=30)
    assert ann.id is None
    assert ann.save() is ann
    assert ann.id == 1
    assert User("Bob", "b@x.io").save().id == 2
    assert raw(db, "SELECT name, email, age, is_active FROM users ORDER BY id") == [
        ("Ann", "a@x.io", 30, 1),
        ("Bob", "b@x.io", None, 1),
    ]


def test_save_again_updates_not_inserts(db):
    ann = User("Ann", "a@x.io").save()
    ann.name, ann.age, ann.is_active = "Anna", 31, False
    ann.save()
    assert raw(db, "SELECT id, name, age, is_active FROM users") == [(1, "Anna", 31, 0)]


def test_update_can_set_nullable_field_to_none(db):
    ann = User("Ann", "a@x.io", age=30).save()
    ann.age = None
    ann.save()
    assert User.get(ann.id).age is None


def test_unique_violation_raises_and_leaves_object_unsaved(db):
    User("Ann", "a@x.io").save()
    dup = User("Other", "a@x.io")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        dup.save()
    assert dup.id is None
    assert raw(db, "SELECT COUNT(*) FROM users") == [(1,)]


def test_failed_update_is_rolled_back(db):
    User("Ann", "a@x.io").save()
    bob = User("Bob", "b@x.io").save()
    bob.email = "a@x.io"
    with pytest.raises(sqlite3.IntegrityError):
        bob.save()
    assert User.get(bob.id).email == "b@x.io"


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"name": None, "email": "x@x.io"}, "User.name не может быть None"),
        ({"name": "X", "email": "x@x.io", "age": "30"}, "ожидался int, получен str"),
        ({"name": "X", "email": "x@x.io", "age": True}, "ожидался int, получен bool"),
        ({"name": "X", "email": "x@x.io", "is_active": 1}, "ожидался bool, получен int"),
        ({"name": "X", "email": "x@x.io", "created_at": "2026-01-01"}, "ожидался datetime"),
    ],
)
def test_type_validation(db, kwargs, message):
    with pytest.raises(ORMError, match=message):
        User(**kwargs).save()
    assert raw(db, "SELECT COUNT(*) FROM users") == [(0,)]


def test_save_after_row_deleted_elsewhere_raises(db):
    ann = User("Ann", "a@x.io").save()
    db.conn.execute("DELETE FROM users")
    db.conn.commit()
    with pytest.raises(ORMError, match="не найден"):
        ann.save()


def test_sql_injection_in_values_is_harmless(db):
    evil = "Robert'); DROP TABLE users; --"
    User(evil, "r@x.io").save()
    assert User.get(name=evil).email == "r@x.io"
    assert raw(db, "SELECT COUNT(*) FROM users") == [(1,)]


def test_unicode_and_empty_strings(db):
    u = User("Анна 🌍", "").save()
    assert User.get(u.id).name == "Анна 🌍"
    assert User.get(email="").id == u.id


# --- get ----------------------------------------------------------------------


def test_get_by_id_roundtrips_all_types(db):
    created = datetime(2026, 11, 27, 12, 30, tzinfo=timezone.utc)
    ann = User("Ann", "a@x.io", age=30, is_active=False, created_at=created).save()
    loaded = User.get(ann.id)
    assert loaded == ann and loaded is not ann
    assert isinstance(loaded.is_active, bool) and loaded.is_active is False
    assert loaded.created_at == created and loaded.created_at.tzinfo is not None


def test_get_missing_returns_none(db):
    assert User.get(42) is None
    assert User.get(email="nobody@x.io") is None


def test_get_by_several_fields(db):
    User("Ann", "a@x.io", age=30).save()
    User("Ann", "a2@x.io", age=40).save()
    assert User.get(name="Ann", age=40).email == "a2@x.io"
    assert User.get(1, name="Ann").email == "a@x.io"
    assert User.get(1, name="Bob") is None


def test_get_by_none_uses_is_null(db):
    User("Ann", "a@x.io", age=30).save()
    User("Bob", "b@x.io").save()
    assert User.get(age=None).name == "Bob"


def test_get_by_bool_and_datetime(db):
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    User("Ann", "a@x.io", is_active=False, created_at=moment).save()
    assert User.get(is_active=False).name == "Ann"
    assert User.get(created_at=moment).name == "Ann"


def test_get_multiple_matches_raises(db):
    User("Ann", "a@x.io").save()
    User("Ann", "a2@x.io").save()
    with pytest.raises(ORMError, match="больше одного"):
        User.get(name="Ann")


def test_get_without_arguments_raises(db):
    with pytest.raises(ORMError, match="требует id"):
        User.get()


def test_get_unknown_field_raises(db):
    with pytest.raises(ORMError, match="нет поля 'password'"):
        User.get(password="x")


# --- delete -------------------------------------------------------------------


def test_delete(db):
    ann = User("Ann", "a@x.io").save()
    bob = User("Bob", "b@x.io").save()
    assert ann.delete() is True
    assert ann.id is None
    assert User.get(1) is None
    assert User.get(bob.id) == bob  # остальные строки на месте


def test_delete_twice_and_unsaved_raise(db):
    ann = User("Ann", "a@x.io").save()
    ann.delete()
    with pytest.raises(ORMError, match="ещё не сохранён"):
        ann.delete()
    with pytest.raises(ORMError, match="ещё не сохранён"):
        User("New", "n@x.io").delete()


def test_delete_row_already_gone_returns_false(db):
    ann = User("Ann", "a@x.io").save()
    stale = User.get(ann.id)
    ann.delete()
    assert stale.delete() is False


def test_deleted_object_can_be_saved_again_as_new(db):
    ann = User("Ann", "a@x.io").save()
    ann.delete()
    ann.save()
    assert ann.id is not None and User.get(email="a@x.io") == ann


# --- другие модели и ошибки использования --------------------------------------


def test_custom_model_with_tablename_float_bytes_date(db):
    @dataclass
    class Product(Model):
        __tablename__ = "catalog"
        title: str
        price: float
        image: Optional[bytes] = None
        released: Optional[date] = None

    db.register(Product)
    p = Product("Чайник", 10, image=b"\x00\xff", released=date(2026, 3, 1)).save()  # int -> float допустим
    loaded = Product.get(p.id)
    assert loaded.price == 10.0 and isinstance(loaded.price, float)
    assert loaded.image == b"\x00\xff" and loaded.released == date(2026, 3, 1)
    assert raw(db, "SELECT COUNT(*) FROM catalog") == [(1,)]


def test_models_with_same_field_names_use_separate_tables(db):
    @dataclass
    class Admin(Model):
        name: str
        email: str

    db.register(Admin)
    User("Ann", "a@x.io").save()
    assert Admin.get(email="a@x.io") is None


def test_unregistered_model_raises():
    @dataclass
    class Note(Model):
        text: str

    with pytest.raises(ORMError, match="не зарегистрирована"):
        Note("hi").save()
    with pytest.raises(ORMError, match="не зарегистрирована"):
        Note.get(1)


def test_model_without_dataclass_decorator_raises(db):
    class Plain(Model):
        text: str

    with pytest.raises(ORMError, match="@dataclass"):
        db.register(Plain)


@pytest.mark.parametrize("annotation", [List[int], Union[int, str], dict])
def test_unsupported_types_raise(db, annotation):
    @dataclass
    class Bad(Model):
        value: annotation  # type: ignore[valid-type]

    with pytest.raises(ORMError):
        db.register(Bad)


def test_invalid_table_name_raises(db):
    @dataclass
    class Evil(Model):
        __tablename__ = 'x"; DROP TABLE users; --'
        text: str

    with pytest.raises(ORMError, match="Недопустимое имя"):
        db.register(Evil)
    assert raw(db, "SELECT name FROM sqlite_master WHERE name = 'users'") == [("users",)]


def test_default_factory_gives_fresh_timestamp(db):
    before = datetime.now(timezone.utc) - timedelta(seconds=1)
    u = User("Ann", "a@x.io").save()
    assert before <= User.get(u.id).created_at <= datetime.now(timezone.utc)
