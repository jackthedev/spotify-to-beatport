"""Beatport API client.

Handles programmatic login authentication and playlist/catalog operations.
"""

from urllib.parse import urlparse, parse_qs

import httpx

from .auth import OAuthClient

AUTH_URL = "https://api.beatport.com/v4/auth/o/authorize/"
LOGIN_URL = "https://api.beatport.com/v4/auth/login/"
# Beatport's own redirect URI used by their internal auth flow
REDIRECT_URI = "https://api.beatport.com/v4/auth/o/post-message/"


class BeatportClient(OAuthClient):
    """Beatport API client using programmatic login flow."""

    SERVICE_NAME = "beatport"
    TOKEN_URL = "https://api.beatport.com/v4/auth/o/token/"
    API_BASE = "https://api.beatport.com/v4"

    def __init__(self, client_id: str, username: str, password: str):
        self.username = username
        self.password = password
        # Beatport doesn't use client_secret — pass empty string to base
        super().__init__(client_id, client_secret="")

    def _build_refresh_request(self, refresh_token: str) -> tuple[dict, dict]:
        """Beatport refresh requires a Bearer header and no client_secret."""
        return {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self.client_id,
        }, {"Authorization": f"Bearer {self._token['access_token']}"}

    def authenticate(self):
        """Authenticate via programmatic login + authorization code exchange.

        Three-step flow: login with credentials to get session cookies,
        use cookies to obtain an auth code, then exchange for tokens.
        """
        print("Logging into Beatport...")

        # Use a session to carry cookies from login through to auth code
        with httpx.Client(timeout=30) as session:
            # Step 1: Login with username/password to get session cookies
            resp = session.post(LOGIN_URL, json={
                "username": self.username,
                "password": self.password,
            })
            resp.raise_for_status()
            data = resp.json()
            if "username" not in data or "email" not in data:
                raise SystemExit(f"Beatport login failed: {data}")
            print(f"  Logged in as {data['username']} <{data['email']}>")

            # Step 2: Request an authorization code via redirect
            resp = session.get(
                AUTH_URL,
                params={
                    "response_type": "code",
                    "client_id": self.client_id,
                    "redirect_uri": REDIRECT_URI,
                },
                follow_redirects=False,
            )

            if resp.status_code not in (301, 302, 303, 307, 308):
                raise SystemExit(f"Expected redirect from Beatport authorize, got {resp.status_code}")

            # Auth code is in the redirect Location header's query string
            location = resp.headers.get("location", "")
            qs = parse_qs(urlparse(location).query)
            auth_code = qs.get("code", [None])[0]

            if not auth_code:
                raise SystemExit("Failed to get authorization code from Beatport.")

        # Step 3: Exchange the auth code for access + refresh tokens
        self._exchange_code(auth_code, REDIRECT_URI)
        print("Beatport authentication successful!")

    # --- Playlist methods ---

    def get_my_playlists(self) -> list[dict]:
        """Get all playlists owned by the current user."""
        playlists = []
        page = 1
        while True:
            data = self._api_get("/my/playlists/", {"page": page, "per_page": 50})
            items = self._extract_items(data)
            if not items:
                break
            for item in items:
                playlists.append({
                    "id": item["id"],
                    "name": item["name"],
                    "track_count": item.get("track_count", 0),
                })
            # Check if there's another page
            if isinstance(data, dict) and data.get("next"):
                page += 1
            else:
                break
        return playlists

    def create_playlist(self, name: str) -> dict:
        """Create a new playlist and return its id and name."""
        data = self._api_post("/my/playlists/", {"name": name})
        return {"id": data["id"], "name": data["name"]}

    def delete_playlist(self, playlist_id: int):
        """Delete a playlist by ID."""
        self._api_delete(f"/my/playlists/{playlist_id}/")

    def add_tracks_to_playlist(self, playlist_id: int, track_ids: list[int]):
        """Add tracks to a playlist by Beatport track IDs."""
        self._api_post(
            f"/my/playlists/{playlist_id}/tracks/bulk/",
            {"track_ids": track_ids},
        )

    def is_track_available(self, track_id: int) -> bool:
        """Check if a track is accessible (not territory-restricted)."""
        try:
            self._api_get(f"/catalog/tracks/{track_id}/")
            return True
        except Exception:
            return False

    # --- Catalog search ---

    def search_tracks(self, **filters) -> list[dict]:
        """Search the Beatport catalog and return normalised track dicts.

        Common filters: name, artist_name. Returns up to 25 results.
        """
        params = {k: v for k, v in filters.items() if v}
        params.setdefault("per_page", 25)
        data = self._api_get("/catalog/tracks/", params)
        items = self._extract_items(data)
        tracks = []
        for item in items:
            tracks.append({
                "id": item["id"],
                "name": item.get("name", ""),
                "artists": [a.get("name", "") for a in item.get("artists", [])],
                "mix_name": item.get("mix_name", ""),
                "label": item.get("label", {}).get("name", ""),
                "bpm": item.get("bpm"),
                "genre": item.get("genre", {}).get("name", ""),
                "is_available_for_streaming": item.get("is_available_for_streaming", False),
            })
        return tracks

    @staticmethod
    def _extract_items(data) -> list:
        """Pull the item list from Beatport's inconsistent response format.

        The API sometimes returns {"results": [...]}, sometimes
        {"results": {"results": [...]}}, and sometimes a bare list.
        """
        if not isinstance(data, dict):
            return data if isinstance(data, list) else []
        results = data.get("results", data)
        if isinstance(results, list):
            return results
        return results.get("results", results.get("items", []))
