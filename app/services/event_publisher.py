"""Публикация доменных событий API Service в RabbitMQ."""

import logging
import pickle
from datetime import UTC, datetime
from typing import Any, Protocol

import pika
from pika.exceptions import AMQPError

from app.core.config import config

logger = logging.getLogger(__name__)


class EventPublisher(Protocol):
    def publish(self, event_type: str, payload: dict[str, Any]) -> None: ...


class RabbitMQEventPublisher:
    """Синхронный publisher на pika для отправки событий в topic exchange RabbitMQ."""

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        user: str | None = None,
        password: str | None = None,
        exchange: str | None = None,
        queue: str | None = None,
    ) -> None:
        self.host = host or config["rabbitmq_host"]
        self.port = port or config["rabbitmq_port"]
        self.user = user or config["rabbitmq_user"]
        self.password = password or config["rabbitmq_password"]
        self.exchange = exchange or config["rabbitmq_exchange"]
        self.queue = queue or config["rabbitmq_queue"]

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        message: dict[str, Any] = {
            "event_type": event_type,
            "timestamp": datetime.now(UTC).isoformat(),
            "payload": payload,
        }
        body = pickle.dumps(message)

        credentials = pika.PlainCredentials(self.user, self.password)
        params = pika.ConnectionParameters(
            host=self.host,
            port=self.port,
            credentials=credentials,
            blocked_connection_timeout=3,
            socket_timeout=3,
            connection_attempts=1,
        )

        connection: pika.BlockingConnection | None = None
        try:
            connection = pika.BlockingConnection(params)
            channel = connection.channel()
            channel.exchange_declare(
                exchange=self.exchange,
                exchange_type="topic",
                durable=True,
            )
            # Гарантируем существование durable-очереди и привязки, даже если
            # Notification Service ещё ни разу не запускался.
            channel.queue_declare(queue=self.queue, durable=True)
            channel.queue_bind(
                queue=self.queue,
                exchange=self.exchange,
                routing_key="#",
            )
            channel.basic_publish(
                exchange=self.exchange,
                routing_key=event_type,
                body=body,
                properties=pika.BasicProperties(
                    content_type="application/python-pickle",
                    delivery_mode=pika.DeliveryMode.Persistent,
                ),
            )
            logger.info("Published event %s to exchange %s", event_type, self.exchange)
        except (AMQPError, OSError) as exc:
            # Брокер не должен ронять основной HTTP-запрос при временной недоступности.
            logger.warning(
                "Failed to publish event %s to RabbitMQ: %s", event_type, exc,
            )
        finally:
            if connection is not None and connection.is_open:
                connection.close()
