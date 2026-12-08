from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings, get_db_url
from app.models.Base import Base

engine = create_engine(get_db_url(), echo=settings.sql_echo, pool_pre_ping=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_database() -> None:
    admin_engine = create_engine(get_db_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": settings.db_name},
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{settings.db_name}"'))
    finally:
        admin_engine.dispose()


def init_db() -> None:
    create_database()
    Base.metadata.create_all(engine)
