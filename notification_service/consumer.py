"""Асинхронный консьюмер RabbitMQ для Notification Service."""

import asyncio
import contextlib
import logging
import pickle
from typing import Any

import aio_pika
from aio_pika.abc import AbstractIncomingMessage, AbstractRobustConnection

from app.core.config import config, get_rabbitmq_url
from notification_service.formatter import format_event
from notification_service.manager import ConnectionManager

logger = logging.getLogger(__name__)


async def dispatch_event(manager: ConnectionManager, event: dict[str, Any]) -> int:
    """Формирует уведомление из события и отправляет его WebSocket-клиентам."""
    formatted = format_event(event)
    if formatted.target_user_id is None:
        return await manager.broadcast(formatted.payload)
    return await manager.send_to_user(formatted.target_user_id, formatted.payload)


class RabbitMQConsumer:
    """Подписывается на очередь RabbitMQ и пересылает события в ConnectionManager."""

    def __init__(
        self,
        manager: ConnectionManager,
        url: str | None = None,
        exchange_name: str | None = None,
        queue_name: str | None = None,
        routing_key: str = "#",
    ) -> None:
        self.manager = manager
        self.url = url or get_rabbitmq_url()
        self.exchange_name = exchange_name or config["rabbitmq_exchange"]
        self.queue_name = queue_name or config["rabbitmq_queue"]
        self.routing_key = routing_key
        self._connection: AbstractRobustConnection | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="rabbitmq-consumer")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._connection = await aio_pika.connect_robust(self.url)
                channel = await self._connection.channel()
                await channel.set_qos(prefetch_count=20)

                exchange = await channel.declare_exchange(
                    self.exchange_name,
                    aio_pika.ExchangeType.TOPIC,
                    durable=True,
                )
                queue = await channel.declare_queue(self.queue_name, durable=True)
                await queue.bind(exchange, routing_key=self.routing_key)

                logger.info(
                    "Subscribed to RabbitMQ queue '%s' (exchange='%s', key='%s')",
                    self.queue_name,
                    self.exchange_name,
                    self.routing_key,
                )
                await queue.consume(self._on_message)
                await self._stop_event.wait()
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001 — брокер может стартовать позже сервиса
                logger.warning("RabbitMQ consumer error (%s). Retrying in 3s...", exc)
                await asyncio.sleep(3)

    async def _on_message(self, message: AbstractIncomingMessage) -> None:
        async with message.process():
            try:
                event = pickle.loads(message.body)
            except (pickle.UnpicklingError, EOFError, ValueError, TypeError) as exc:
                logger.warning("Ignoring malformed message from RabbitMQ: %s", exc)
                return

            if not isinstance(event, dict):
                logger.warning("Ignoring non-dict event from RabbitMQ")
                return

            delivered = await dispatch_event(self.manager, event)
            logger.info(
                "Processed event %s -> delivered to %s client(s)",
                event.get("event_type"),
                delivered,
            )
