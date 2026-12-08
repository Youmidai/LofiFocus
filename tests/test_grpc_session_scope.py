"""gRPC должен видеть изменения, закоммиченные другим подключением БД."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import grpc
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.Administrator import Administrator
from app.models.Base import Base
from app.models.FocusSession import FocusSession
from app.models.Listener import Listener
from app.models.Mood import Mood
from app.models.Playlist import Playlist
from app.models.Track import Track
from grpc_service import recommendation_server
from proto import recommendations_pb2, recommendations_pb2_grpc


def test_rpc_sees_committed_playlist_changes(tmp_path, monkeypatch) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'recommendations.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(recommendation_server, "SessionLocal", sessions)
    with sessions() as db:
        admin = Administrator(email="admin@example.com", username="admin", password="hash")
        listener = Listener(email="listener@example.com", username="listener", password="hash")
        mood = Mood(name="Focus")
        db.add_all([admin, listener, mood])
        db.flush()
        playlist = Playlist(title="P", description="", mood_id=mood.id, created_by=admin.id)
        db.add(playlist)
        db.flush()
        db.add(FocusSession(
            listener_id=listener.id, playlist_id=playlist.id, started_at=datetime.now(UTC),
            planned_duration_sec=600, status="active",
        ))
        db.commit()
        listener_id, playlist_id, mood_id, admin_id = listener.id, playlist.id, mood.id, admin.id

    server = grpc.server(ThreadPoolExecutor(max_workers=10))
    recommendations_pb2_grpc.add_RecommendationServiceServicer_to_server(
        recommendation_server.RecommendationService(), server,
    )
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
            grpc.channel_ready_future(channel).result(timeout=5)
            stub = recommendations_pb2_grpc.RecommendationServiceStub(channel)
            request = recommendations_pb2.TrackRecommendationRequest(listener_id=listener_id)
            assert not stub.RecommendTracks(request, timeout=5).tracks
            with sessions() as db:
                track = Track(title="New", file_url="http://x/new", duration_sec=180, bpm=85, added_by_id=admin_id)
                track.moods.append(db.get(Mood, mood_id))
                playlist = db.get(Playlist, playlist_id)
                playlist.tracks.append(track)
                db.commit()
                track_id = track.id
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: stub.RecommendTracks(request, timeout=5), range(16)))
            assert all([t.track_id for t in result.tracks] == [track_id] for result in results)
    finally:
        server.stop(None).wait()
        engine.dispose()
