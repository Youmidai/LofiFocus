"""Тесты ЛР4: события API, pickle-сериализация, websockets-сервер и CLI-клиент."""

import asyncio
import pickle
import socket
import uuid
from collections.abc import Iterator
from functools import partial
from typing import Any

import pytest
import websockets
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from websockets.exceptions import ConnectionClosedError

from app.api.deps import get_db, get_event_publisher
from app.core.config import config
from app.core.security import create_access_token, hash_password
from app.main import app as api_app
from app.models.Administrator import Administrator
from app.services.event_publisher import RabbitMQEventPublisher
from clients.notification_client import format_cli_message
from notification_service import main as notif_main
from notification_service.consumer import RabbitMQConsumer, dispatch_event
from notification_service.formatter import format_event
from notification_service.manager import ConnectionManager


class _RecordingPublisher:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        self.events.append((event_type, payload))


@pytest.fixture
def api_db(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def recorded_events() -> _RecordingPublisher:
    return _RecordingPublisher()


@pytest.fixture
def api_client(
    api_db: Session,
    recorded_events: _RecordingPublisher,
) -> Iterator[TestClient]:
    api_app.dependency_overrides[get_db] = lambda: api_db
    api_app.dependency_overrides[get_event_publisher] = lambda: recorded_events
    try:
        yield TestClient(api_app)
    finally:
        api_app.dependency_overrides.clear()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/login", data={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


async def _recv_dict(ws: Any) -> dict[str, Any]:  # noqa: ANN401
    raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
    assert isinstance(raw, bytes)
    data = pickle.loads(raw)
    assert isinstance(data, dict)
    return data


# ---------- Публикация событий из API Service ----------
def test_api_publishes_track_playlist_and_session_events(
    api_client: TestClient,
    api_db: Session,
    recorded_events: _RecordingPublisher,
) -> None:
    api_db.add(
        Administrator(
            email="boss@mail.com",
            username="boss",
            password=hash_password("secret123"),
            type="administrator",
        ),
    )
    api_db.commit()
    admin_token = _login(api_client, "boss", "secret123")

    reg = api_client.post(
        "/register",
        json={"email": "fan@mail.com", "username": "fan", "password": "password123"},
    )
    assert reg.status_code == 201
    listener_id = reg.json()["id"]
    listener_token = _login(api_client, "fan", "password123")

    mood_resp = api_client.post(
        "/moods", json={"name": "Study"}, headers=_auth(admin_token),
    )
    mood_id = mood_resp.json()["id"]

    track_resp = api_client.post(
        "/tracks",
        headers=_auth(admin_token),
        json={
            "title": "Rainy Loop",
            "file_url": "http://x/rain",
            "duration_sec": 180,
            "bpm": 85,
            "mood_ids": [mood_id],
        },
    )
    assert track_resp.status_code == 201

    playlist_resp = api_client.post(
        "/playlists",
        headers=_auth(admin_token),
        json={
            "title": "Deep Study",
            "description": "",
            "mood_id": mood_id,
            "track_ids": [track_resp.json()["id"]],
        },
    )
    assert playlist_resp.status_code == 201
    playlist_id = playlist_resp.json()["id"]

    start_resp = api_client.post(
        "/sessions",
        headers=_auth(listener_token),
        json={"playlist_id": playlist_id, "planned_duration_sec": 1500},
    )
    assert start_resp.status_code == 201
    session_id = start_resp.json()["id"]

    finish_resp = api_client.post(
        f"/sessions/{session_id}/finish", headers=_auth(listener_token),
    )
    assert finish_resp.status_code == 200

    event_types = [ev_type for ev_type, _ in recorded_events.events]
    assert event_types == [
        "track.created",
        "playlist.created",
        "session.started",
        "session.finished",
    ]

    _, playlist_payload = recorded_events.events[1]
    assert playlist_payload["playlist_id"] == playlist_id
    assert playlist_payload["title"] == "Deep Study"
    assert playlist_payload["mood_name"] == "Study"

    _, finish_payload = recorded_events.events[3]
    assert finish_payload["listener_id"] == listener_id
    assert finish_payload["session_id"] == session_id
    assert finish_payload["status"] == "completed"
    assert finish_payload["completed_sessions_count"] == 1


# ---------- Форматирование уведомлений и CLI (pickle) ----------
def test_format_events_and_cli_rendering() -> None:
    finished = format_event(
        {
            "event_type": "session.finished",
            "timestamp": "2026-11-24T12:00:00+00:00",
            "payload": {
                "listener_id": 7,
                "playlist_title": "Night Coding",
                "planned_duration_sec": 1500,
                "actual_duration_sec": 1520,
                "completed_sessions_count": 3,
            },
        },
    )
    assert finished.target_user_id == 7
    assert finished.payload["type"] == "session.finished"
    assert "Night Coding" in finished.payload["message"]
    assert "3" in finished.payload["message"]

    cli_line = format_cli_message(pickle.dumps(finished.payload))
    assert "(session.finished)" in cli_line
    assert "Night Coding" in cli_line

    created = format_event(
        {
            "event_type": "playlist.created",
            "payload": {"title": "Rainy Beats", "mood_name": "Chill"},
        },
    )
    assert created.target_user_id is None
    assert "Rainy Beats" in created.payload["message"]


# ---------- Чистый WebSocket-сервер Notification Service (без uvicorn) ----------
def test_websocket_rejects_invalid_token() -> None:
    async def _scenario() -> int:
        mgr = ConnectionManager()
        handler = partial(notif_main.handle_client, conn_manager=mgr)
        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with websockets.connect(f"ws://127.0.0.1:{port}/ws?token=bad") as ws:
                with pytest.raises(ConnectionClosedError) as exc_info:
                    await ws.recv()
                return exc_info.value.rcvd.code if exc_info.value.rcvd else 0

    assert asyncio.run(_scenario()) == 1008


def test_websocket_receives_targeted_and_broadcast_notifications() -> None:
    token_user_1 = create_access_token(user_id=1, role="listener")
    token_user_2 = create_access_token(user_id=2, role="listener")

    async def _scenario() -> None:
        mgr = ConnectionManager()
        handler = partial(notif_main.handle_client, conn_manager=mgr)
        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            url_1 = f"ws://127.0.0.1:{port}/ws?token={token_user_1}"
            url_2 = f"ws://127.0.0.1:{port}/ws?token={token_user_2}"

            async with (
                websockets.connect(url_1) as ws1,
                websockets.connect(url_2) as ws2,
            ):
                welcome_1 = await _recv_dict(ws1)
                welcome_2 = await _recv_dict(ws2)
                assert welcome_1["type"] == "system.connected"
                assert welcome_1["data"]["user_id"] == 1
                assert welcome_2["data"]["user_id"] == 2
                assert mgr.active_connections_count == 2

                # Адресное событие — получает только user_id=1
                delivered_targeted = await dispatch_event(
                    mgr,
                    {
                        "event_type": "session.finished",
                        "payload": {
                            "listener_id": 1,
                            "playlist_title": "Focus Mix",
                            "planned_duration_sec": 600,
                            "actual_duration_sec": 600,
                            "completed_sessions_count": 1,
                        },
                    },
                )
                assert delivered_targeted == 1
                msg_1 = await _recv_dict(ws1)
                assert msg_1["type"] == "session.finished"
                assert "Focus Mix" in msg_1["message"]

                # Широковещательное событие — получают оба пользователя
                delivered_broadcast = await dispatch_event(
                    mgr,
                    {
                        "event_type": "playlist.created",
                        "payload": {
                            "playlist_id": 10,
                            "title": "Autumn Lofi",
                            "mood_name": "Chill",
                        },
                    },
                )
                assert delivered_broadcast == 2
                assert (await _recv_dict(ws1))["type"] == "playlist.created"
                assert (await _recv_dict(ws2))["type"] == "playlist.created"

    asyncio.run(_scenario())


def test_websocket_delivers_missed_notifications_after_reconnect() -> None:
    """События, пришедшие пока клиент оффлайн, доставляются сразу при подключении."""
    token_user_1 = create_access_token(user_id=1, role="listener")

    async def _scenario() -> None:
        mgr = ConnectionManager()
        handler = partial(notif_main.handle_client, conn_manager=mgr)

        # Клиент ещё не подключён — приходят 2 общих события и 1 адресное для user_id=1
        for i in range(1, 3):
            await dispatch_event(
                mgr,
                {
                    "event_type": "playlist.created",
                    "payload": {"playlist_id": i, "title": f"Offline Playlist {i}"},
                },
            )
        await dispatch_event(
            mgr,
            {
                "event_type": "session.finished",
                "payload": {
                    "listener_id": 1,
                    "playlist_title": "Offline Playlist 1",
                    "planned_duration_sec": 600,
                    "actual_duration_sec": 600,
                    "completed_sessions_count": 1,
                },
            },
        )

        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            url = f"ws://127.0.0.1:{port}/ws?token={token_user_1}"

            async with websockets.connect(url) as ws:
                assert (await _recv_dict(ws))["type"] == "system.connected"
                m1 = await _recv_dict(ws)
                m2 = await _recv_dict(ws)
                m3 = await _recv_dict(ws)
                assert [m1["type"], m2["type"], m3["type"]] == [
                    "playlist.created",
                    "playlist.created",
                    "session.finished",
                ]
                assert "Offline Playlist 1" in m1["message"]
                assert "Offline Playlist 2" in m2["message"]

            # Повторное подключение не дублирует уже доставленные уведомления
            async with websockets.connect(url) as ws:
                assert (await _recv_dict(ws))["type"] == "system.connected"
                await ws.send("ping")
                assert (await _recv_dict(ws))["type"] == "system.pong"

    asyncio.run(_scenario())


# ---------- Интеграционные тесты с реальным RabbitMQ ----------
def _is_rabbitmq_available() -> bool:
    addr = (config["rabbitmq_host"], config["rabbitmq_port"])
    try:
        with socket.create_connection(addr, timeout=1):
            return True
    except OSError:
        return False


@pytest.mark.skipif(
    not _is_rabbitmq_available(),
    reason="RabbitMQ is not running locally",
)
def test_rabbitmq_end_to_end_delivery() -> None:
    """RabbitMQEventPublisher (pickle) -> RabbitMQConsumer -> ConnectionManager."""

    class _FakeWebSocket:
        def __init__(self) -> None:
            self.received: list[dict[str, Any]] = []
            self.got_message = asyncio.Event()

        async def send(self, message: bytes | str) -> None:
            assert isinstance(message, bytes)
            self.received.append(pickle.loads(message))
            self.got_message.set()

    async def _scenario() -> list[dict[str, Any]]:
        suffix = uuid.uuid4().hex[:8]
        exchange = f"lofifocus.test.{suffix}"
        queue = f"lofifocus.test.queue.{suffix}"

        mgr = ConnectionManager()
        ws = _FakeWebSocket()
        mgr.connect(42, ws)

        consumer = RabbitMQConsumer(mgr, exchange_name=exchange, queue_name=queue)
        await consumer.start()
        try:
            await asyncio.sleep(0.5)
            publisher = RabbitMQEventPublisher(exchange=exchange, queue=queue)
            publisher.publish(
                "session.finished",
                {
                    "listener_id": 42,
                    "playlist_title": "Integration Lofi",
                    "planned_duration_sec": 300,
                    "actual_duration_sec": 300,
                    "completed_sessions_count": 2,
                },
            )
            await asyncio.wait_for(ws.got_message.wait(), timeout=5.0)
            return ws.received
        finally:
            await consumer.stop()

    messages = asyncio.run(_scenario())
    assert len(messages) == 1
    assert messages[0]["type"] == "session.finished"
    assert "Integration Lofi" in messages[0]["message"]


@pytest.mark.skipif(
    not _is_rabbitmq_available(),
    reason="RabbitMQ is not running locally",
)
def test_rabbitmq_offline_server_and_client_receive_all_five_events() -> None:
    """Сервер и клиент выключены -> 5 событий -> запуск -> всё доставлено."""

    class _FakeWebSocket:
        def __init__(self) -> None:
            self.received: list[dict[str, Any]] = []

        async def send(self, message: bytes | str) -> None:
            assert isinstance(message, bytes)
            self.received.append(pickle.loads(message))

    async def _scenario() -> list[dict[str, Any]]:
        suffix = uuid.uuid4().hex[:8]
        exchange = f"lofifocus.offline.{suffix}"
        queue = f"lofifocus.offline.queue.{suffix}"

        # 1. Ни Notification Service, ни клиент не запущены. API шлёт 5 событий.
        publisher = RabbitMQEventPublisher(exchange=exchange, queue=queue)
        for i in range(1, 6):
            publisher.publish(
                "playlist.created",
                {"playlist_id": i, "title": f"Playlist #{i}", "mood_name": "Focus"},
            )

        # 2. Запускается Notification Service (клиент оффлайн) -> забирает все 5.
        mgr = ConnectionManager()
        consumer = RabbitMQConsumer(mgr, exchange_name=exchange, queue_name=queue)
        await consumer.start()
        try:
            for _ in range(30):
                if len(mgr._pending_broadcasts) == 5:
                    break
                await asyncio.sleep(0.1)

            # 3. Подключается клиент и получает все 5 накопленных уведомлений.
            ws = _FakeWebSocket()
            mgr.connect(7, ws)
            await mgr.flush_pending(7, ws)
            return ws.received
        finally:
            await consumer.stop()

    messages = asyncio.run(_scenario())
    assert len(messages) == 5
    assert [m["data"]["playlist_id"] for m in messages] == [1, 2, 3, 4, 5]
