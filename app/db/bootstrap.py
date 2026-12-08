"""Однократное создание таблиц перед запуском сервисов в Compose."""

from app import models  # noqa: F401
from app.db.session import engine
from app.models.Base import Base


if __name__ == "__main__":
    Base.metadata.create_all(engine)
    engine.dispose()
    print("Database schema is ready.")
