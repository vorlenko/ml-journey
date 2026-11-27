"""Модели приложения поверх mini_orm."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from mini_orm import Model


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@dataclass
class User(Model):
    name: str
    email: str = field(metadata={"unique": True})
    age: Optional[int] = None
    is_active: bool = True
    created_at: datetime = field(default_factory=utc_now)
