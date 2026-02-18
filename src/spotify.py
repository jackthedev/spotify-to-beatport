"""Spotify API client.

Handles OAuth2 PKCE authentication and read-only playlist/track access.
"""

import base64
import hashlib
import secrets
import webbrowser
from urllib.parse import urlencode, urlparse, parse_qs

from .auth import OAuthClient, run_oauth_callback

AUTH_URL = "https://accounts.spotify.com/authorize"
REDIRECT_URI = "http://127.0.0.1:8888/callback"
# Read-only scopes — we never modify Spotify playlists
SCOPES = "playlist-read-private playlist-read-collaborative"


class SpotifyClient(OAuthClient):
    """Spotify API client using OAuth2 PKCE flow."""

    SERVICE_NAME = "spotify"
    TOKEN_URL = "https://accounts.spotify.com/api/token"
    API_BASE = "https://api.spotify.com/v1"
    # Spotify Dev Mode has extremely aggressive rate limits — start slower
    MIN_DELAY = 0.5

    def _build_refresh_request(self, refresh_token: str) -> tuple[dict, dict]:
        """Spotify PKCE refresh uses client_id only — no client_secret needed."""
        return {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self.client_id,
        }, {}

    def authenticate(self):
        """Run OAuth2 Authorization Code + PKCE flow via browser."""
        # Generate PKCE challenge: random verifier -> SHA256 -> base64url (RFC 7636)
        code_verifier = secrets.token_urlsafe(64)
        code_challenge = hashlib.sha256(code_verifier.encode()).digest()
        code_challenge_b64 = base64.urlsafe_b64encode(code_challenge).rstrip(b"=").decode()

        # Build and open the authorization URL
        state = secrets.token_urlsafe(16)
        auth_params = urlencode({
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPES,
            "state": state,
            "code_challenge_method": "S256",
            "code_challenge": code_challenge_b64,
        })

        print("Opening browser for Spotify login...")
        webbrowser.open(f"{AUTH_URL}?{auth_params}")

        # Wait for the OAuth callback on localhost
        auth_code = run_oauth_callback(port=8888, state=state)
        if not auth_code:
            raise SystemExit("Failed to get authorization code from Spotify.")

        # Exchange the auth code for access + refresh tokens
        self._exchange_code(auth_code, REDIRECT_URI, code_verifier=code_verifier)
        print("Spotify authentication successful!")

    # --- API methods ---

    def get_playlists(self) -> tuple[str, list[dict]]:
        """Get playlists owned by the current user.

        Returns (display_name, playlists) where each playlist has
        id, name, and track_count.
        """
        me = self._api_get("/me")
        my_id = me["id"]
        display_name = me.get("display_name", my_id)

        playlists = []
        path = "/me/playlists"
        params = {"limit": 50}
        while path:
            data = self._api_get(path, params)
            for item in data["items"]:
                # Only include playlists owned by the current user
                if item["owner"]["id"] != my_id:
                    continue
                # Spotify migrated from "tracks" to "items" for the track summary
                track_info = item.get("items") or item.get("tracks") or {}
                playlists.append({
                    "id": item["id"],
                    "name": item["name"],
                    "track_count": track_info.get("total", 0),
                    "snapshot_id": item.get("snapshot_id", ""),
                })
            path, params = self._next_page(data)
        return display_name, playlists

    def get_playlist_tracks(self, playlist_id: str) -> list[dict]:
        """Get all tracks in a playlist, normalised to a common dict shape.

        Paginates through all items and skips non-track entries (e.g. episodes).
        """
        tracks = []
        path = f"/playlists/{playlist_id}/items"
        params = {"limit": 100, "additional_types": "track"}
        while path:
            data = self._api_get(path, params)
            for entry in data["items"]:
                # Spotify returns "item" or "track" depending on API version
                track = entry.get("item") or entry.get("track")
                if not track or not track.get("id"):
                    continue
                if track.get("type") != "track":
                    continue
                tracks.append({
                    "spotify_id": track["id"],
                    "name": track["name"],
                    "artists": [a["name"] for a in track.get("artists", [])],
                    "album": track.get("album", {}).get("name", ""),
                    "duration_ms": track.get("duration_ms", 0),
                })
            path, params = self._next_page(data)

        return tracks

    @staticmethod
    def _next_page(data: dict) -> tuple[str | None, dict | None]:
        """Extract next page path and params from Spotify's full pagination URL."""
        next_url = data.get("next")
        if not next_url:
            return None, None
        # Spotify returns absolute URLs — strip the base to get a relative path
        parsed = urlparse(next_url)
        path = parsed.path.replace("/v1", "")
        params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        return path, params
