"""Реестр активных WebSocket-подключений и буфер пропущенных уведомлений."""

import logging
import pickle
from collections import defaultdict, deque
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class WebSocketLike(Protocol):
    async def send(self, message: bytes | str) -> None: ...


class ConnectionManager:
    """Управляет WebSocket-подключениями и хранит буфер недоставленных уведомлений.

    Если уведомление пришло из RabbitMQ, когда клиент оффлайн, оно сохраняется
    в буфере и отправляется пользователю сразу после его подключения к WebSocket.
    """

    def __init__(self, max_pending: int = 100) -> None:
        self._max_pending = max_pending
        self._connections: dict[int, set[WebSocketLike]] = defaultdict(set)
        self._event_seq = 0
        self._pending_by_user: dict[int, deque[tuple[int, dict[str, Any]]]] = (
            defaultdict(lambda: deque(maxlen=self._max_pending))
        )
        self._pending_broadcasts: deque[tuple[int, dict[str, Any]]] = deque(
            maxlen=self._max_pending,
        )
        self._user_broadcast_cursor: dict[int, int] = {}

    @property
    def active_connections_count(self) -> int:
        return sum(len(sockets) for sockets in self._connections.values())

    def reset(self) -> None:
        self._connections.clear()
        self._pending_by_user.clear()
        self._pending_broadcasts.clear()
        self._user_broadcast_cursor.clear()
        self._event_seq = 0

    def connect(self, user_id: int, websocket: WebSocketLike) -> None:
        self._connections[user_id].add(websocket)
        logger.info(
            "WebSocket connected: user_id=%s (total=%s)",
            user_id,
            self.active_connections_count,
        )

    def disconnect(self, user_id: int, websocket: WebSocketLike) -> None:
        sockets = self._connections.get(user_id)
        if not sockets:
            return
        sockets.discard(websocket)
        if not sockets:
            del self._connections[user_id]
        logger.info(
            "WebSocket disconnected: user_id=%s (total=%s)",
            user_id,
            self.active_connections_count,
        )

    async def send_to_user(self, user_id: int, notification: dict[str, Any]) -> int:
        self._event_seq += 1
        seq = self._event_seq
        sockets = list(self._connections.get(user_id, ()))
        delivered = await self._send_many(user_id, sockets, notification)
        if delivered == 0:
            self._pending_by_user[user_id].append((seq, notification))
            logger.info(
                "User %s is offline; buffered notification %s (pending=%s)",
                user_id,
                notification.get("type"),
                len(self._pending_by_user[user_id]),
            )
        return delivered

    async def broadcast(self, notification: dict[str, Any]) -> int:
        self._event_seq += 1
        seq = self._event_seq
        self._pending_broadcasts.append((seq, notification))
        delivered = 0
        for user_id, sockets in list(self._connections.items()):
            sent = await self._send_many(user_id, list(sockets), notification)
            if sent > 0:
                self._user_broadcast_cursor[user_id] = seq
                delivered += sent
        if delivered == 0:
            logger.info(
                "No active clients; buffered broadcast %s (pending=%s)",
                notification.get("type"),
                len(self._pending_broadcasts),
            )
        return delivered

    async def flush_pending(self, user_id: int, websocket: WebSocketLike) -> int:
        """Досылает пользователю все пропущенные адресные и общие уведомления."""
        last_broadcast = self._user_broadcast_cursor.get(user_id, 0)
        pending_broadcasts = [
            (seq, "broadcast", payload)
            for seq, payload in self._pending_broadcasts
            if seq > last_broadcast
        ]
        user_queue = self._pending_by_user.get(user_id)
        pending_direct = [
            (seq, "direct", payload)
            for seq, payload in (list(user_queue) if user_queue else [])
        ]

        combined = sorted(
            pending_broadcasts + pending_direct,
            key=lambda item: item[0],
        )
        if not combined:
            return 0

        flushed = 0
        for seq, kind, payload in combined:
            try:
                await websocket.send(pickle.dumps(payload))
            except Exception as exc:  # noqa: BLE001 — обрыв сокета при досылке
                logger.warning(
                    "Failed to flush notification to user_id=%s: %s", user_id, exc,
                )
                self.disconnect(user_id, websocket)
                break
            flushed += 1
            if kind == "broadcast":
                self._user_broadcast_cursor[user_id] = seq
            elif user_queue and user_queue[0][0] == seq:
                user_queue.popleft()

        if user_queue is not None and not user_queue:
            self._pending_by_user.pop(user_id, None)
        return flushed

    async def _send_many(
        self,
        user_id: int,
        sockets: list[WebSocketLike],
        notification: dict[str, Any],
    ) -> int:
        data = pickle.dumps(notification)
        delivered = 0
        for ws in sockets:
            try:
                await ws.send(data)
                delivered += 1
            except Exception as exc:  # noqa: BLE001 — обрыв сокета не ломает рассылку
                logger.warning(
                    "Failed to send notification to user_id=%s: %s", user_id, exc,
                )
                self.disconnect(user_id, ws)
        return delivered
