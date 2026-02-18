"""Tests for config persistence functions."""

import json

import pytest

from src.config import (
    load_playlists,
    save_playlists,
    load_token,
    save_token,
    delete_token,
    load_unmatched,
    save_unmatched,
    get_credentials,
    load_track_cache,
    save_track_cache,
    clear_playlist_cache,
)


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    """Redirect all config paths to a temp directory."""
    import src.config as config_mod

    monkeypatch.setattr(config_mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config_mod, "AUTH_DIR", tmp_path / "auth")
    monkeypatch.setattr(config_mod, "PLAYLISTS_FILE", tmp_path / "playlists.json")
    monkeypatch.setattr(config_mod, "UNMATCHED_FILE", tmp_path / "unmatched.json")
    monkeypatch.setattr(config_mod, "TRACK_CACHE_FILE", tmp_path / "track_cache.json")
    return tmp_path


# --- Playlists ---

class TestPlaylists:
    def test_load_empty(self, config_dir):
        assert load_playlists() == []

    def test_save_and_load(self, config_dir):
        data = [{"spotify_id": "abc", "beatport_playlist_name": "Test"}]
        save_playlists(data)
        assert load_playlists() == data

    def test_overwrite(self, config_dir):
        save_playlists([{"id": 1}])
        save_playlists([{"id": 2}])
        assert load_playlists() == [{"id": 2}]


# --- Tokens ---

class TestTokens:
    def test_load_missing(self, config_dir):
        assert load_token("spotify") is None

    def test_save_and_load(self, config_dir):
        token = {"access_token": "abc123", "expires_at": 9999999999}
        save_token("spotify", token)
        assert load_token("spotify") == token

    def test_separate_services(self, config_dir):
        save_token("spotify", {"access_token": "sp"})
        save_token("beatport", {"access_token": "bp"})
        assert load_token("spotify")["access_token"] == "sp"
        assert load_token("beatport")["access_token"] == "bp"

    def test_delete_existing(self, config_dir):
        save_token("spotify", {"access_token": "abc"})
        delete_token("spotify")
        assert load_token("spotify") is None

    def test_delete_missing_is_noop(self, config_dir):
        delete_token("spotify")  # should not raise


# --- Unmatched ---

class TestUnmatched:
    def test_load_empty(self, config_dir):
        assert load_unmatched() == {}

    def test_save_and_load(self, config_dir):
        data = {"My Playlist": [{"name": "Track", "artists": ["Artist"]}]}
        save_unmatched(data)
        assert load_unmatched() == data


# --- Track cache ---

class TestTrackCache:
    def test_load_empty(self, config_dir):
        assert load_track_cache() == {}

    def test_save_and_load(self, config_dir):
        cache = {
            "sp_pl_1": {
                "snapshot_id": "abc123",
                "tracks": [{"spotify_id": "t1", "name": "Track A", "artists": ["Artist"], "album": "", "duration_ms": 0}],
            }
        }
        save_track_cache(cache)
        assert load_track_cache() == cache

    def test_clear_existing(self, config_dir):
        cache = {
            "sp_pl_1": {"snapshot_id": "abc", "tracks": []},
            "sp_pl_2": {"snapshot_id": "def", "tracks": []},
        }
        save_track_cache(cache)
        clear_playlist_cache("sp_pl_1")
        result = load_track_cache()
        assert "sp_pl_1" not in result
        assert "sp_pl_2" in result

    def test_clear_missing_is_noop(self, config_dir):
        save_track_cache({"sp_pl_1": {"snapshot_id": "abc", "tracks": []}})
        clear_playlist_cache("nonexistent")  # should not raise
        assert "sp_pl_1" in load_track_cache()


# --- Credentials ---

class TestCredentials:
    def test_missing_credentials_raises(self, monkeypatch):
        import src.config as config_mod
        monkeypatch.setattr(config_mod, "load_env", lambda: {})

        with pytest.raises(SystemExit, match="Missing credentials"):
            get_credentials()

    def test_partial_credentials_raises(self, monkeypatch):
        import src.config as config_mod
        monkeypatch.setattr(
            config_mod,
            "load_env",
            lambda: {"SPOTIFY_CLIENT_ID": "abc"},
        )

        with pytest.raises(SystemExit, match="SPOTIFY_CLIENT_SECRET"):
            get_credentials()

    def test_valid_credentials(self, monkeypatch):
        import src.config as config_mod
        creds = {
            "SPOTIFY_CLIENT_ID": "sp_id",
            "SPOTIFY_CLIENT_SECRET": "sp_secret",
            "BEATPORT_CLIENT_ID": "bp_id",
            "BEATPORT_USERNAME": "bp_user",
            "BEATPORT_PASSWORD": "bp_pass",
        }
        monkeypatch.setattr(config_mod, "load_env", lambda: creds)

        result = get_credentials()
        assert result == creds
