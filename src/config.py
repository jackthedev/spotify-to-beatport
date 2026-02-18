"""Configuration loading and persistent state management.

Handles .env credentials, token storage, playlist mappings, and
unmatched track records. All persistent data lives in data/ (gitignored).
"""

import json
from pathlib import Path

from dotenv import dotenv_values

# All persistent state lives under data/ in the project root (gitignored)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
AUTH_DIR = DATA_DIR / "auth"
LOG_FILE = PROJECT_ROOT / "sync.log"
PLAYLISTS_FILE = DATA_DIR / "playlists.json"
UNMATCHED_FILE = DATA_DIR / "unmatched.json"
TRACK_CACHE_FILE = DATA_DIR / "track_cache.json"


def _ensure_dirs():
    """Create data directories if they don't exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    AUTH_DIR.mkdir(parents=True, exist_ok=True)


# --- Credentials ---

def load_env() -> dict:
    """Load credentials from .env file in project root or cwd."""
    for candidate in [Path.cwd() / ".env", PROJECT_ROOT / ".env"]:
        if candidate.exists():
            return dotenv_values(candidate)
    return {}


def get_credentials(*keys: str) -> dict:
    """Return API credentials from .env, raising on missing values.

    Pass specific keys to validate only those (e.g. Spotify-only commands).
    With no keys, validates all credentials are present.
    """
    env = load_env()
    required = keys or (
        "SPOTIFY_CLIENT_ID",
        "SPOTIFY_CLIENT_SECRET",
        "BEATPORT_CLIENT_ID",
        "BEATPORT_USERNAME",
        "BEATPORT_PASSWORD",
    )
    missing = [k for k in required if not env.get(k)]
    if missing:
        raise SystemExit(
            f"Missing credentials in .env: {', '.join(missing)}\n"
            "Copy .env.example to .env and fill in your credentials."
        )
    return env


# --- Playlist mappings ---

def load_playlists() -> list[dict]:
    """Load saved Spotify-to-Beatport playlist mappings."""
    _ensure_dirs()
    if PLAYLISTS_FILE.exists():
        return json.loads(PLAYLISTS_FILE.read_text())
    return []


def save_playlists(playlists: list[dict]):
    """Persist Spotify-to-Beatport playlist mappings to disk."""
    _ensure_dirs()
    PLAYLISTS_FILE.write_text(json.dumps(playlists, indent=2))


# --- Token storage ---

def load_token(service: str) -> dict | None:
    """Load a saved OAuth token for the given service, or None if absent."""
    _ensure_dirs()
    path = AUTH_DIR / f"{service}-token.json"
    if path.exists():
        return json.loads(path.read_text())
    return None


def save_token(service: str, token: dict):
    """Persist an OAuth token to disk for the given service."""
    _ensure_dirs()
    path = AUTH_DIR / f"{service}-token.json"
    path.write_text(json.dumps(token, indent=2))


def delete_token(service: str):
    """Remove a saved token file so re-auth starts fresh."""
    path = AUTH_DIR / f"{service}-token.json"
    if path.exists():
        path.unlink()


# --- Unmatched tracks ---

def load_unmatched() -> dict:
    """Load the record of tracks that couldn't be matched on Beatport."""
    _ensure_dirs()
    if UNMATCHED_FILE.exists():
        return json.loads(UNMATCHED_FILE.read_text())
    return {}


def save_unmatched(data: dict):
    """Persist the unmatched tracks record to disk."""
    _ensure_dirs()
    UNMATCHED_FILE.write_text(json.dumps(data, indent=2))


# --- Track cache ---

def load_track_cache() -> dict:
    """Load the cached Spotify tracks keyed by playlist ID."""
    _ensure_dirs()
    if TRACK_CACHE_FILE.exists():
        return json.loads(TRACK_CACHE_FILE.read_text())
    return {}


def save_track_cache(cache: dict):
    """Persist the track cache to disk."""
    _ensure_dirs()
    TRACK_CACHE_FILE.write_text(json.dumps(cache, indent=2))


def clear_playlist_cache(spotify_playlist_id: str):
    """Remove one playlist's entry from the track cache."""
    cache = load_track_cache()
    if spotify_playlist_id in cache:
        del cache[spotify_playlist_id]
        save_track_cache(cache)
