"""Загрузка .env, приоритет окружения и проверка значений настроек."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_dotenv_and_environment_priority(tmp_path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DB_HOST=dotenv-db\nDB_PORT=5433\nSQL_ECHO=true\n"
        "JWT_ALGORITHM=HS384\nGRPC_INIT_DB=false\nHTTP_PORT=8082\n",
        encoding="utf-8",
    )
    for name in ("DB_HOST", "DB_PORT", "SQL_ECHO", "JWT_ALGORITHM", "GRPC_INIT_DB"):
        monkeypatch.delenv(name, raising=False)
    loaded = Settings(_env_file=env_file)
    assert loaded.db_host == "dotenv-db"
    assert loaded.db_port == 5433
    assert loaded.sql_echo is True
    assert loaded.grpc_init_db is False
    assert loaded.jwt_algorithm == "HS384"
    monkeypatch.setenv("DB_HOST", "container-db")
    monkeypatch.setenv("DB_PORT", "5434")
    overridden = Settings(_env_file=env_file)
    assert overridden.db_host == "container-db"
    assert overridden.db_port == 5434


@pytest.mark.parametrize("name,value", [("DB_PORT", "70000"), ("GRPC_PORT", "invalid"), ("JWT_EXPIRE_MINUTES", "0")])
def test_invalid_environment_is_rejected(monkeypatch, name, value) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
