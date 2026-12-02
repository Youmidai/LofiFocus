"""WebSocket-сервер Notification Service на чистом websockets (без FastAPI/Uvicorn).

Запуск: python -m notification_service.main
"""

import asyncio
import logging
import pickle
from urllib.parse import parse_qs, urlparse

import jwt
import websockets
from websockets.asyncio.server import ServerConnection
from websockets.exceptions import ConnectionClosed

from app.core.config import config
from app.core.security import decode_access_token
from notification_service.consumer import RabbitMQConsumer
from notification_service.manager import ConnectionManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

manager = ConnectionManager()
consumer = RabbitMQConsumer(manager)


def _extract_token(websocket: ServerConnection) -> str | None:
    if websocket.request is None:
        return None
    query = parse_qs(urlparse(websocket.request.path).query)
    tokens = query.get("token")
    return tokens[0] if tokens else None


async def handle_client(
    websocket: ServerConnection,
    conn_manager: ConnectionManager = manager,
) -> None:
    """Обработчик входящего клиентского WebSocket-подключения."""
    token = _extract_token(websocket)
    if not token:
        await websocket.close(code=1008, reason="Missing token")
        return

    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        await websocket.close(code=1008, reason="Invalid or expired token")
        return

    conn_manager.connect(user_id, websocket)
    welcome = {
        "type": "system.connected",
        "title": "Подключение установлено",
        "message": f"Вы подписаны на уведомления LofiFocus (user_id={user_id}).",
        "data": {"user_id": user_id, "role": payload.get("role")},
    }
    await websocket.send(pickle.dumps(welcome))
    await conn_manager.flush_pending(user_id, websocket)

    try:
        async for raw_msg in websocket:
            if isinstance(raw_msg, str) and raw_msg.strip().lower() == "ping":
                await websocket.send(
                    pickle.dumps({"type": "system.pong", "message": "pong"}),
                )
    except ConnectionClosed:
        pass
    finally:
        conn_manager.disconnect(user_id, websocket)


async def run_server(
    host: str | None = None,
    port: int | None = None,
) -> None:
    listen_host = host or config["notification_host"]
    listen_port = port if port is not None else config["notification_port"]

    await consumer.start()
    try:
        # Слушающий WebSocket-сокет (без uvicorn/FastAPI)
        async with websockets.serve(handle_client, listen_host, listen_port):
            logger.info(
                "Notification WebSocket server listening on ws://%s:%s/ws",
                listen_host,
                listen_port,
            )
            await asyncio.Future()
    finally:
        await consumer.stop()


def main() -> None:
    try:
        asyncio.run(run_server())
    except KeyboardInterrupt:
        logger.info("Notification Service stopped.")


if __name__ == "__main__":
    main()
