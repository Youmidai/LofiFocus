"""Повторяемая подготовка небольшого каталога для защиты ЛР5."""

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.repositories.AdministratorRepo import AdministratorRepo
from app.repositories.ListenerRepo import ListenerRepo
from app.repositories.MoodRepo import MoodRepo
from app.repositories.PlaylistRepo import PlaylistRepo
from app.repositories.TrackRepo import TrackRepo
from app.repositories.UserRepo import UserRepository


def seed_demo() -> None:
    with SessionLocal() as db:
        users = UserRepository(db)
        admin_name = settings.demo_admin_username
        admin = users.find_by_username(admin_name)
        if admin is None:
            admin = AdministratorRepo(db).create(
                email="demo-admin@example.com", username=admin_name,
                password=hash_password(settings.demo_admin_password),
                type="administrator",
            )
        elif admin.type != "administrator":
            raise ValueError(f"{admin_name} already exists with a different role")

        listener_name = settings.demo_username
        listener = users.find_by_username(listener_name)
        if listener is None:
            listener = ListenerRepo(db).create(
                email="demo@example.com", username=listener_name,
                password=hash_password(settings.demo_password),
                type="listener",
            )
        elif listener.type != "listener":
            raise ValueError(f"{listener_name} already exists with a different role")

        moods = MoodRepo(db)
        mood = moods.find_by_name("Demo Focus")
        if mood is None:
            mood = moods.create(name="Demo Focus")
        tracks = TrackRepo(db)
        track = next((t for t in tracks.read_all() if t.file_url == "/static/demo-loop.mp3"), None)
        if track is None:
            track = tracks.create(
                title="Demo Loop", file_url="/static/demo-loop.mp3",
                duration_sec=180, bpm=85, added_by_id=admin.id,
            )
        if mood not in track.moods:
            track.moods.append(mood)
        playlists = PlaylistRepo(db)
        playlist = next((p for p in playlists.read_all() if p.title == "Demo Playlist"), None)
        if playlist is None:
            playlist = playlists.create(
                title="Demo Playlist", description="Каталог для защиты ЛР5",
                mood_id=mood.id, created_by=admin.id,
            )
        if track not in playlist.tracks:
            playlist.tracks.append(track)
        db.commit()
        print(f"Admin: {admin_name}; listener: {listener_name}")
        print(f"playlist_id={playlist.id}; track_id={track.id}; mood_id={mood.id}")
        print("Demo catalog is ready (track metadata only).")


if __name__ == "__main__":
    seed_demo()
