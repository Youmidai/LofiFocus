"""CLI-клиент для получения уведомлений LofiFocus в реальном времени по WebSocket.

Примеры запуска:
  python -m clients.notification_client --username fan --password password123
  python -m clients.notification_client --token <JWT>
"""

import argparse
import asyncio
import pickle
import sys
from datetime import datetime
from urllib.parse import urlencode

import httpx
import websockets
from websockets.exceptions import ConnectionClosed, WebSocketException


def login_and_get_token(api_url: str, username: str, password: str) -> str:
    url = f"{api_url.rstrip('/')}/login"
    response = httpx.post(
        url,
        data={"username": username, "password": password},
        timeout=10.0,
    )
    if response.status_code != 200:
        msg = f"Ошибка авторизации ({response.status_code}): {response.text}"
        raise RuntimeError(msg)
    return str(response.json()["access_token"])


def format_cli_message(raw: bytes | str) -> str:
    if isinstance(raw, bytes):
        try:
            data = pickle.loads(raw)
        except (pickle.UnpicklingError, EOFError, ValueError, TypeError):
            return f"[RAW] {raw!r}"
    else:
        return f"[TEXT] {raw}"

    if not isinstance(data, dict):
        return f"[MSG] {data!r}"

    timestamp = data.get("timestamp")
    if isinstance(timestamp, str):
        try:
            dt = datetime.fromisoformat(timestamp).astimezone()
            time_str = dt.strftime("%H:%M:%S")
        except ValueError:
            time_str = timestamp
    else:
        time_str = datetime.now().strftime("%H:%M:%S")  # noqa: DTZ005

    msg_type = data.get("type", "event")
    title = data.get("title") or msg_type
    message = data.get("message") or ""
    return f"[{time_str}] ({msg_type}) {title}: {message}"


async def listen_notifications(ws_url: str, token: str) -> None:
    separator = "&" if "?" in ws_url else "?"
    full_url = f"{ws_url}{separator}{urlencode({'token': token})}"
    print(f"Подключение к {ws_url}...")

    # Клиентский WebSocket-сокет
    async with websockets.connect(full_url) as websocket:
        print("Соединение открыто. Ожидание уведомлений (Ctrl+C для выхода)...")
        async for raw_message in websocket:
            print(format_cli_message(raw_message), flush=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="CLI-клиент уведомлений LofiFocus (WebSocket).",
    )
    parser.add_argument(
        "--api-url",
        default="http://127.0.0.1:8000",
        help="URL API Service (для /login)",
    )
    parser.add_argument(
        "--ws-url",
        default="ws://127.0.0.1:8001/ws",
        help="WebSocket URL Notification Service",
    )
    parser.add_argument(
        "--token",
        help="Готовый JWT-токен (если указан, /login не вызывается)",
    )
    parser.add_argument("--username", help="Имя пользователя или email для входа")
    parser.add_argument("--password", help="Пароль для входа")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token: str | None = args.token

    if not token:
        if not args.username or not args.password:
            print(
                "Укажите либо --token, либо пару --username и --password.",
                file=sys.stderr,
            )
            return 2
        try:
            token = login_and_get_token(args.api_url, args.username, args.password)
        except (httpx.HTTPError, RuntimeError) as exc:
            print(f"Не удалось войти: {exc}", file=sys.stderr)
            return 1

    try:
        asyncio.run(listen_notifications(args.ws_url, token))
    except KeyboardInterrupt:
        print("\nОтключение клиента.")
    except ConnectionClosed as exc:
        print(
            f"Сервер закрыл соединение: code={exc.code}, reason={exc.reason}",
            file=sys.stderr,
        )
        return 1
    except (WebSocketException, OSError) as exc:
        print(f"Ошибка WebSocket-подключения: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
