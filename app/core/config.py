"""Типизированные настройки: окружение процесса → .env → значения по умолчанию."""

from pathlib import Path
from urllib.parse import quote

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",  # В .env есть также порты, используемые только Compose.
    )

    db_name: str = "lofidb"
    db_user: str = "admin"
    db_password: str = Field(default="admin123", repr=False)
    db_host: str = "localhost"
    db_port: int = Field(default=5432, ge=1, le=65535)
    sql_echo: bool = False

    jwt_secret: str = Field(default="dev-only-secret-change-me-in-production", repr=False)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=60, gt=0)

    rabbitmq_host: str = "localhost"
    rabbitmq_port: int = Field(default=5672, ge=1, le=65535)
    rabbitmq_user: str = "guest"
    rabbitmq_password: str = Field(default="guest", repr=False)
    rabbitmq_exchange: str = "lofifocus.events"
    rabbitmq_queue: str = "lofifocus.notifications"

    grpc_host: str = "localhost"
    grpc_port: int = Field(default=50051, ge=1, le=65535)
    grpc_init_db: bool = True

    notification_host: str = "0.0.0.0"
    notification_port: int = Field(default=8001, ge=1, le=65535)

    demo_admin_username: str = "demo-admin"
    demo_admin_password: str = Field(default="admin12345", repr=False)
    demo_username: str = "demo"
    demo_password: str = Field(default="demo12345", repr=False)


settings = Settings()


def get_db_url(db_name: str | None = None) -> str:
    from sqlalchemy.engine import URL

    return URL.create(
        "postgresql+psycopg2",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=db_name or settings.db_name,
    ).render_as_string(hide_password=False)


def get_rabbitmq_url() -> str:
    return (
        f"amqp://{quote(settings.rabbitmq_user, safe='')}:{quote(settings.rabbitmq_password, safe='')}"
        f"@{settings.rabbitmq_host}:{settings.rabbitmq_port}/"
    )
