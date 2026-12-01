"""Формирование пользовательских уведомлений из событий RabbitMQ."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass
class FormattedNotification:
    """Уведомление, готовое к отправке по WebSocket.

    target_user_id=None означает широковещательную отправку всем подключённым клиентам.
    """

    target_user_id: int | None
    payload: dict[str, Any]


def _format_duration(seconds: int) -> str:
    minutes, secs = divmod(max(0, int(seconds)), 60)
    if minutes and secs:
        return f"{minutes} мин {secs} сек"
    if minutes:
        return f"{minutes} мин"
    return f"{secs} сек"


def format_event(event: dict[str, Any]) -> FormattedNotification:
    event_type = str(event.get("event_type", "unknown"))
    timestamp = str(event.get("timestamp") or datetime.now(UTC).isoformat())
    data = event.get("payload") if isinstance(event.get("payload"), dict) else {}

    if event_type == "session.started":
        listener_id = _to_int(data.get("listener_id"))
        playlist_id = data.get("playlist_id", "?")
        playlist_title = data.get("playlist_title") or f"#{playlist_id}"
        planned = _format_duration(data.get("planned_duration_sec", 0))
        return FormattedNotification(
            target_user_id=listener_id,
            payload={
                "type": event_type,
                "title": "Фокус-сессия запущена",
                "message": (
                    f"Плейлист «{playlist_title}», план: {planned}. Удачной работы!"
                ),
                "timestamp": timestamp,
                "data": data,
            },
        )

    if event_type == "session.finished":
        listener_id = _to_int(data.get("listener_id"))
        playlist_id = data.get("playlist_id", "?")
        playlist_title = data.get("playlist_title") or f"#{playlist_id}"
        actual = _format_duration(data.get("actual_duration_sec", 0))
        planned = _format_duration(data.get("planned_duration_sec", 0))
        completed_count = data.get("completed_sessions_count")
        streak_part = (
            f" Всего завершено сессий: {completed_count}."
            if completed_count is not None
            else ""
        )
        return FormattedNotification(
            target_user_id=listener_id,
            payload={
                "type": event_type,
                "title": "Фокус-сессия завершена",
                "message": (
                    f"Плейлист «{playlist_title}» завершён "
                    f"(фактически {actual} из {planned}).{streak_part}"
                ),
                "timestamp": timestamp,
                "data": data,
            },
        )

    if event_type == "playlist.created":
        title = data.get("title", "Без названия")
        mood_name = data.get("mood_name", "")
        mood_part = f" (настроение: {mood_name})" if mood_name else ""
        return FormattedNotification(
            target_user_id=None,
            payload={
                "type": event_type,
                "title": "Новый плейлист в каталоге",
                "message": f"Добавлен плейлист «{title}»{mood_part}.",
                "timestamp": timestamp,
                "data": data,
            },
        )

    if event_type == "track.created":
        title = data.get("title", "Без названия")
        bpm = data.get("bpm")
        bpm_part = f" ({bpm} BPM)" if bpm else ""
        return FormattedNotification(
            target_user_id=None,
            payload={
                "type": event_type,
                "title": "Новый трек в каталоге",
                "message": f"Добавлен трек «{title}»{bpm_part}.",
                "timestamp": timestamp,
                "data": data,
            },
        )

    return FormattedNotification(
        target_user_id=_to_int(data.get("listener_id") or data.get("user_id")),
        payload={
            "type": event_type,
            "title": f"Событие: {event_type}",
            "message": "Получено новое уведомление.",
            "timestamp": timestamp,
            "data": data,
        },
    )


def _to_int(value: Any) -> int | None:  # noqa: ANN401
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
