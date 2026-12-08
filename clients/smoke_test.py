"""Проверка запущенной системы через HTTP и настоящий WebSocket."""

import argparse
import asyncio
import pickle
import uuid
from urllib.parse import urlencode

import httpx
import websockets


async def check_system(args: argparse.Namespace) -> None:
    suffix = uuid.uuid4().hex[:10]
    async with httpx.AsyncClient(base_url=args.api_url, timeout=15) as api:
        async def request(method: str, path: str, **kwargs):
            response = await api.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()

        async def login(username: str, password: str) -> str:
            data = await request("POST", "/login", data={"username": username, "password": password})
            return data["access_token"]

        assert (await request("GET", "/health"))["status"] == "ok"
        admin_token = await login(args.admin_username, args.admin_password)
        admin_auth = {"Authorization": f"Bearer {admin_token}"}
        username = f"smoke-{suffix}"
        user = await request("POST", "/register", json={
            "email": f"{username}@example.com", "username": username, "password": "smoke12345",
        })
        token = await login(username, "smoke12345")
        auth = {"Authorization": f"Bearer {token}"}

        if args.second_api_url:
            async with httpx.AsyncClient(base_url=args.second_api_url, timeout=15) as other:
                response = await other.get("/users/me", headers=auth)
                response.raise_for_status()
                assert response.json()["id"] == user["id"]
                print("OK: второй API видит пользователя и принимает JWT первого API", flush=True)

        separator = "&" if "?" in args.ws_url else "?"
        async with websockets.connect(f"{args.ws_url}{separator}{urlencode({'token': token})}") as ws:
            async def wait_event(event_type: str, field: str, entity_id: int) -> None:
                async def receive() -> None:
                    async for raw in ws:
                        message = pickle.loads(raw)
                        if message.get("type") == event_type and message.get("data", {}).get(field) == entity_id:
                            return
                    raise RuntimeError("WebSocket closed before the event arrived")

                await asyncio.wait_for(receive(), timeout=20)
                print(f"OK: RabbitMQ -> WebSocket: {event_type}", flush=True)

            mood = await request("POST", "/moods", headers=admin_auth, json={"name": f"Smoke {suffix}"})
            track_data = {
                "title": f"Smoke {suffix}", "file_url": f"http://example.com/{suffix}.mp3",
                "duration_sec": 180, "bpm": 85, "mood_ids": [mood["id"]],
            }
            track = await request("POST", "/tracks", headers=admin_auth, json=track_data)
            await wait_event("track.created", "track_id", track["id"])
            playlist = await request("POST", "/playlists", headers=admin_auth, json={
                "title": f"Smoke {suffix}", "description": "Lab5 smoke test",
                "mood_id": mood["id"], "track_ids": [track["id"]],
            })
            await wait_event("playlist.created", "playlist_id", playlist["id"])
            session = await request("POST", "/sessions", headers=auth, json={
                "playlist_id": playlist["id"], "planned_duration_sec": 600,
            })
            await wait_event("session.started", "session_id", session["id"])
            params = {"mood_id": mood["id"]}
            playlists = await request("GET", "/recommendations/playlists", headers=auth, params=params)
            tracks = await request("GET", "/recommendations/tracks", headers=auth, params=params)
            assert playlist["id"] in [item["id"] for item in playlists]
            assert track["id"] in [item["id"] for item in tracks]
            print("OK: API -> gRPC -> PostgreSQL: рекомендации плейлистов и треков", flush=True)

            track_data["title"] += " added later"
            track_data["file_url"] += "-later"
            new_track = await request("POST", "/tracks", headers=admin_auth, json=track_data)
            await request("POST", f"/playlists/{playlist['id']}/tracks/{new_track['id']}", headers=admin_auth)
            tracks = await request("GET", "/recommendations/tracks", headers=auth, params=params)
            assert new_track["id"] in [item["id"] for item in tracks]
            print("OK: gRPC видит трек, добавленный после первого запроса", flush=True)

            await request("POST", f"/sessions/{session['id']}/finish", headers=auth)
            await wait_event("session.finished", "session_id", session["id"])
    print("Все проверки системы пройдены.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://localhost:8080")
    parser.add_argument("--ws-url", default="ws://localhost:8080/ws")
    parser.add_argument("--second-api-url")
    parser.add_argument("--admin-username", default="demo-admin")
    parser.add_argument("--admin-password", default="admin12345")
    asyncio.run(check_system(parser.parse_args()))


if __name__ == "__main__":
    main()
