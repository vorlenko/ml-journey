"""Демонстрация mini_orm: python demo.py [путь к .db] (по умолчанию база в памяти)."""

import sqlite3
import sys

from mini_orm import Database, ORMError
from models import User


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else ":memory:"
    with Database(path) as db:
        db.register(User)

        ann = User("Ann", "ann@example.com", age=30).save()
        bob = User("Bob", "bob@example.com").save()
        print("save()   ->", ann)
        print("save()   ->", bob)

        ann.age = 31
        ann.save()
        print("update   ->", User.get(ann.id))

        print("get(email=...) ->", User.get(email="bob@example.com"))
        print("get(999)       ->", User.get(999))

        try:
            User("Fake Ann", "ann@example.com").save()
        except sqlite3.IntegrityError as exc:
            print("UNIQUE   ->", exc)

        try:
            User("Bad", "bad@example.com", age="тридцать").save()  # type: ignore[arg-type]
        except ORMError as exc:
            print("тип      ->", exc)

        print("delete() ->", bob.delete(), "| get после удаления:", User.get(email="bob@example.com"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
