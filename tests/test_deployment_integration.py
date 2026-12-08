"""Сквозная проверка отдельных процессов с настройками через окружение."""

import argparse
import asyncio
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import pytest

from app.core.config import settings
from app.db import demo
from app.models.Base import Base
from app.models.Playlist import Playlist
from clients.smoke_test import check_system
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def broker_available() -> bool:
    try:
        with socket.create_connection((settings.rabbitmq_host, settings.rabbitmq_port), timeout=1):
            return True
    except OSError:
        return False


@pytest.mark.skipif(not broker_available(), reason="RabbitMQ is not running")
def test_services_in_separate_processes(engine, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(demo, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    demo.seed_demo()
    demo.seed_demo()
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Playlist).where(Playlist.title == "Demo Playlist")) == 1

    grpc_port, api_port, ws_port, api_port_2 = free_port(), free_port(), free_port(), free_port()
    env = os.environ.copy()
    env.update({
        "DB_HOST": str(engine.url.host), "DB_PORT": str(engine.url.port or 5432),
        "DB_NAME": engine.url.database, "DB_USER": engine.url.username,
        "DB_PASSWORD": engine.url.password, "GRPC_HOST": "127.0.0.1",
        "GRPC_PORT": str(grpc_port), "GRPC_INIT_DB": "false",
        "NOTIFICATION_HOST": "127.0.0.1", "NOTIFICATION_PORT": str(ws_port),
        "JWT_SECRET": "deployment-test-shared-secret", "PYTHONUNBUFFERED": "1",
        "RABBITMQ_HOST": settings.rabbitmq_host, "RABBITMQ_PORT": str(settings.rabbitmq_port),
        "RABBITMQ_USER": settings.rabbitmq_user, "RABBITMQ_PASSWORD": settings.rabbitmq_password,
        "RABBITMQ_EXCHANGE": f"lofifocus.deployment.{api_port}",
        "RABBITMQ_QUEUE": f"lofifocus.deployment.{api_port}",
    })
    root = Path(__file__).resolve().parents[1]
    commands = [
        ("grpc", ["-m", "grpc_service.recommendation_server"], grpc_port),
        ("notifications", ["-m", "notification_service.main"], ws_port),
        ("api", ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)], api_port),
        ("api-2", ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port_2)], api_port_2),
    ]
    processes = []
    logs = []
    try:
        for name, command, port in commands:
            log_path = tmp_path / f"{name}.log"
            log = log_path.open("w", encoding="utf-8")
            logs.append(log)
            process = subprocess.Popen(
                [sys.executable, *command], cwd=root, env=env,
                stdout=log, stderr=subprocess.STDOUT,
            )
            processes.append(process)
            deadline = time.monotonic() + 20
            while True:
                assert process.poll() is None, log_path.read_text(encoding="utf-8", errors="replace")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    assert time.monotonic() < deadline, f"{name} did not start"
                    time.sleep(0.1)
        # Дождаться именно подписки на брокер, а не только WebSocket-порта.
        deadline = time.monotonic() + 15
        notification_log = tmp_path / "notifications.log"
        while "Subscribed to RabbitMQ" not in notification_log.read_text(encoding="utf-8", errors="replace"):
            assert time.monotonic() < deadline, notification_log.read_text(encoding="utf-8", errors="replace")
            time.sleep(0.1)
        asyncio.run(check_system(argparse.Namespace(
            api_url=f"http://127.0.0.1:{api_port}", ws_url=f"ws://127.0.0.1:{ws_port}/ws",
            second_api_url=f"http://127.0.0.1:{api_port_2}", admin_username="demo-admin", admin_password="admin12345",
        )))
    finally:
        for process in reversed(processes):
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        for log in logs:
            log.close()
        # Удалить только очередь и exchange этого теста.
        import pika

        connection = pika.BlockingConnection(pika.ConnectionParameters(
            host=settings.rabbitmq_host, port=settings.rabbitmq_port,
            credentials=pika.PlainCredentials(settings.rabbitmq_user, settings.rabbitmq_password),
        ))
        try:
            channel = connection.channel()
            channel.queue_delete(queue=env["RABBITMQ_QUEUE"])
            channel.exchange_delete(exchange=env["RABBITMQ_EXCHANGE"])
        finally:
            connection.close()
        # Сквозной тест коммитит данные: очистить тестовую БД для остальных тестов.
        with engine.begin() as connection:
            for table in reversed(Base.metadata.sorted_tables):
                connection.execute(table.delete())
