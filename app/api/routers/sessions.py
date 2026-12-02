from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from app.api.deps import (
    DbDep,
    EventPublisherDep,
    ListenerDep,
    PlaylistRepoDep,
    SessionRepoDep,
    not_found,
)
from app.api.schemas import FocusSessionCreate, FocusSessionOut
from app.models.FocusSession import FocusSession

# Фокус-сессии доступны только слушателям и только свои собственные.
router = APIRouter(prefix="/sessions", tags=["focus sessions"])


def _own_session(sessions: SessionRepoDep, listener: ListenerDep, session_id: int) -> FocusSession:
    session = sessions.read(session_id)
    if session is None or session.listener_id != listener.id:
        raise not_found("Session")
    return session


@router.post("", response_model=FocusSessionOut, status_code=status.HTTP_201_CREATED)
def start_session(
    data: FocusSessionCreate,
    listener: ListenerDep,
    sessions: SessionRepoDep,
    playlists: PlaylistRepoDep,
    publisher: EventPublisherDep,
    db: DbDep,
) -> FocusSession:
    playlist = playlists.read(data.playlist_id)
    if playlist is None:
        raise not_found("Playlist")
    if any(s.status == "active" for s in sessions.list_by_listener(listener.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have an active session")
    session = sessions.create(
        listener_id=listener.id,
        playlist_id=data.playlist_id,
        started_at=datetime.now(UTC),
        planned_duration_sec=data.planned_duration_sec,
        status="active",
    )
    db.commit()
    publisher.publish(
        "session.started",
        {
            "listener_id": listener.id,
            "username": listener.username,
            "session_id": session.id,
            "playlist_id": playlist.id,
            "playlist_title": playlist.title,
            "planned_duration_sec": session.planned_duration_sec,
            "started_at": session.started_at.isoformat(),
        },
    )
    return session


@router.get("", response_model=list[FocusSessionOut])
def list_my_sessions(listener: ListenerDep, sessions: SessionRepoDep) -> list[FocusSession]:
    return sessions.list_by_listener(listener.id)


@router.get("/{session_id}", response_model=FocusSessionOut)
def get_my_session(session_id: int, listener: ListenerDep, sessions: SessionRepoDep) -> FocusSession:
    return _own_session(sessions, listener, session_id)


@router.post("/{session_id}/finish", response_model=FocusSessionOut)
def finish_session(
    session_id: int,
    listener: ListenerDep,
    sessions: SessionRepoDep,
    publisher: EventPublisherDep,
    db: DbDep,
) -> FocusSession:
    session = _own_session(sessions, listener, session_id)
    if session.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, "Session is not active")
    ended_at = datetime.now(UTC)
    sessions.update(session.id, status="completed", ended_at=ended_at)
    db.commit()

    started_at = session.started_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=UTC)
    actual_duration_sec = max(0, int((ended_at - started_at).total_seconds()))
    completed_count = sum(
        1 for s in sessions.list_by_listener(listener.id) if s.status == "completed"
    )

    publisher.publish(
        "session.finished",
        {
            "listener_id": listener.id,
            "username": listener.username,
            "session_id": session.id,
            "playlist_id": session.playlist_id,
            "playlist_title": session.playlist.title if session.playlist else "",
            "planned_duration_sec": session.planned_duration_sec,
            "actual_duration_sec": actual_duration_sec,
            "status": session.status,
            "ended_at": ended_at.isoformat(),
            "completed_sessions_count": completed_count,
        },
    )
    return session
