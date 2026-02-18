"""Tests for the Rich UI table builders and live sync display."""

from unittest.mock import patch

from src.ui import playlist_table, status_table, unmatched_table, sync_results_table, SyncDisplay


class TestPlaylistTable:
    def test_numbered_columns_and_rows(self):
        playlists = [
            {"name": "Playlist A", "track_count": 10},
            {"name": "Playlist B", "track_count": 25},
        ]
        table = playlist_table(playlists, numbered=True)
        assert table.row_count == 2
        assert len(table.columns) == 3  # #, Playlist, Tracks

    def test_unnumbered_columns(self):
        playlists = [{"name": "Playlist A", "track_count": 5}]
        table = playlist_table(playlists, numbered=False)
        assert table.row_count == 1
        assert len(table.columns) == 2  # Playlist, Tracks

    def test_missing_track_count_defaults_to_zero(self):
        playlists = [{"name": "Playlist A"}]
        table = playlist_table(playlists, numbered=True)
        assert table.row_count == 1

    def test_empty_list(self):
        table = playlist_table([], numbered=True)
        assert table.row_count == 0


class TestStatusTable:
    def test_synced_and_unsynced(self):
        playlists = [
            {"spotify_name": "A", "beatport_playlist_name": "BP A", "beatport_playlist_id": 42},
            {"spotify_name": "B", "beatport_playlist_name": "BP B", "beatport_playlist_id": None},
        ]
        table = status_table(playlists)
        assert table.row_count == 2
        assert len(table.columns) == 3  # Spotify, Beatport, Status

    def test_empty_list(self):
        table = status_table([])
        assert table.row_count == 0


class TestUnmatchedTable:
    def test_rows_match_tracks(self):
        tracks = [
            {"artists": ["Artist 1"], "name": "Track A"},
            {"artists": ["Artist 2", "Artist 3"], "name": "Track B"},
        ]
        table = unmatched_table("Test Playlist", tracks)
        assert table.row_count == 2
        assert len(table.columns) == 2  # Artist, Track

    def test_empty_tracks(self):
        table = unmatched_table("Empty", [])
        assert table.row_count == 0


class TestSyncResultsTable:
    def test_columns_and_rows(self):
        results = [
            {"name": "Playlist A", "matched": 38, "unmatched": 1, "added": 38},
            {"name": "Playlist B", "matched": 30, "unmatched": 1, "added": 30},
        ]
        table = sync_results_table(results)
        assert table.row_count == 2
        assert len(table.columns) == 4  # Playlist, Matched, Added, Unmatched

    def test_empty_results(self):
        table = sync_results_table([])
        assert table.row_count == 0


class TestSyncDisplay:
    def test_finish_playlist_sets_synced_message(self):
        """finish_playlist should set the note to 'Synced to Beatport'."""
        display = SyncDisplay(["Playlist A"])
        # Don't actually start the Live display
        display._live = type("FakeLive", (), {"update": lambda self, t: None, "start": lambda self: None, "stop": lambda self: None})()
        display.begin_playlist("Playlist A")
        display.set_status("Playlist A", "Adding 38 tracks to Beatport...")
        display.finish_playlist("Playlist A")
        assert display._states["Playlist A"]["message"] == "Synced to Beatport"
        assert display._states["Playlist A"]["status"] == "done"

    def test_finish_clears_stale_status(self):
        """finish_playlist should replace any previous status message."""
        display = SyncDisplay(["Playlist A"])
        display._live = type("FakeLive", (), {"update": lambda self, t: None, "start": lambda self: None, "stop": lambda self: None})()
        display.begin_playlist("Playlist A")
        display.set_status("Playlist A", "rate limited, retrying in 30s")
        display.finish_playlist("Playlist A")
        assert display._states["Playlist A"]["message"] == "Synced to Beatport"
