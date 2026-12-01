import os

from sqlalchemy.engine import URL

config = {
    "db_name": os.getenv("DB_NAME", "lofidb"),
    "admin_user": os.getenv("DB_USER", "admin"),
    "admin_password": os.getenv("DB_PASSWORD", "admin123"),
    "db_host": os.getenv("DB_HOST", "localhost"),
    "sql_echo": False,
    # JWT
    "jwt_secret": os.getenv("JWT_SECRET", "dev-only-secret-change-me-in-production"),
    "jwt_algorithm": "HS256",
    "jwt_expire_minutes": int(os.getenv("JWT_EXPIRE_MINUTES", "60")),
    # RabbitMQ
    "rabbitmq_host": os.getenv("RABBITMQ_HOST", "localhost"),
    "rabbitmq_port": int(os.getenv("RABBITMQ_PORT", "5672")),
    "rabbitmq_user": os.getenv("RABBITMQ_USER", "guest"),
    "rabbitmq_password": os.getenv("RABBITMQ_PASSWORD", "guest"),
    "rabbitmq_exchange": os.getenv("RABBITMQ_EXCHANGE", "lofifocus.events"),
    "rabbitmq_queue": os.getenv("RABBITMQ_QUEUE", "lofifocus.notifications"),
    # Notification Service
    "notification_host": os.getenv("NOTIFICATION_HOST", "0.0.0.0"),
    "notification_port": int(os.getenv("NOTIFICATION_PORT", "8001")),
}


def get_db_url(db_name: str | None = None) -> str:
    return URL.create(
        "postgresql+psycopg2",
        username=config["admin_user"],
        password=config["admin_password"],
        host=config["db_host"],
        database=db_name or config["db_name"],
    ).render_as_string(hide_password=False)


def get_rabbitmq_url() -> str:
    return (
        f"amqp://{config['rabbitmq_user']}:{config['rabbitmq_password']}"
        f"@{config['rabbitmq_host']}:{config['rabbitmq_port']}/"
    )
