"""Tests for the sync orchestrator.

Tests the delete-and-recreate sync flow: delete old playlist, create fresh,
match each track, deduplicate, add in batches.
"""

from unittest.mock import MagicMock, patch

import pytest

from src.sync import sync_playlist


@pytest.fixture
def mock_spotify():
    client = MagicMock()
    client.get_playlist_tracks.return_value = [
        {"spotify_id": "sp1", "name": "Track A", "artists": ["Artist 1"]},
        {"spotify_id": "sp2", "name": "Track B", "artists": ["Artist 2"]},
        {"spotify_id": "sp3", "name": "Track C", "artists": ["Artist 3"]},
    ]
    return client


@pytest.fixture
def mock_beatport():
    client = MagicMock()
    client.create_playlist.return_value = {"id": 99, "name": "Test"}
    client.add_tracks_to_playlist.return_value = None
    client.delete_playlist.return_value = None
    return client


class TestSyncPlaylist:
    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_all_tracks_matched(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        mock_match.side_effect = [
            {"id": 101, "name": "Track A", "mix_name": "Extended Mix"},
            {"id": 102, "name": "Track B", "mix_name": "Extended Mix"},
            {"id": 103, "name": "Track C", "mix_name": "Original Mix"},
        ]

        result = sync_playlist(mock_spotify, mock_beatport, "sp_pl_1", "Test")

        assert result["matched"] == 3
        assert result["unmatched"] == 0
        assert result["added"] == 3
        assert result["beatport_playlist_id"] == 99
        mock_beatport.create_playlist.assert_called_once_with("Test")
        mock_beatport.add_tracks_to_playlist.assert_called_once_with(99, [101, 102, 103])

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_some_tracks_unmatched(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        mock_match.side_effect = [
            {"id": 101, "name": "Track A", "mix_name": ""},
            None,  # Track B not found
            {"id": 103, "name": "Track C", "mix_name": ""},
        ]

        result = sync_playlist(mock_spotify, mock_beatport, "sp_pl_1", "Test")

        assert result["matched"] == 2
        assert result["unmatched"] == 1
        assert result["added"] == 2
        assert len(result["unmatched_tracks"]) == 1
        assert result["unmatched_tracks"][0]["name"] == "Track B"

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track", return_value=None)
    def test_all_unmatched(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        result = sync_playlist(mock_spotify, mock_beatport, "sp_pl_1", "Test")

        assert result["matched"] == 0
        assert result["unmatched"] == 3
        assert result["added"] == 0
        mock_beatport.add_tracks_to_playlist.assert_not_called()

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_deletes_existing_playlist_before_recreating(
        self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport
    ):
        mock_match.return_value = {"id": 101, "name": "Track A", "mix_name": ""}

        result = sync_playlist(
            mock_spotify, mock_beatport, "sp_pl_1", "Test", beatport_playlist_id=77,
        )

        # Old playlist deleted, new one created
        mock_beatport.delete_playlist.assert_called_once_with(77)
        mock_beatport.create_playlist.assert_called_once_with("Test")
        # New ID is from create_playlist, not the old one
        assert result["beatport_playlist_id"] == 99

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_no_beatport_id_skips_delete(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        mock_match.return_value = {"id": 101, "name": "Track A", "mix_name": ""}

        sync_playlist(mock_spotify, mock_beatport, "sp_pl_1", "Test", beatport_playlist_id=None)

        mock_beatport.delete_playlist.assert_not_called()
        mock_beatport.create_playlist.assert_called_once()

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_delete_failure_continues(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        """If deleting the old playlist fails, sync should still continue."""
        mock_beatport.delete_playlist.side_effect = Exception("404 Not Found")
        mock_match.side_effect = [
            {"id": 101, "name": "Track A", "mix_name": ""},
            {"id": 102, "name": "Track B", "mix_name": ""},
            {"id": 103, "name": "Track C", "mix_name": ""},
        ]

        result = sync_playlist(
            mock_spotify, mock_beatport, "sp_pl_1", "Test", beatport_playlist_id=77,
        )

        mock_beatport.delete_playlist.assert_called_once_with(77)
        mock_beatport.create_playlist.assert_called_once()
        assert result["matched"] == 3

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_deduplicates_matched_tracks(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        """Two Spotify tracks matching the same Beatport track: only added once."""
        mock_match.side_effect = [
            {"id": 101, "name": "Track A", "mix_name": "Original Mix"},
            {"id": 101, "name": "Track A", "mix_name": "Original Mix"},  # duplicate
            {"id": 103, "name": "Track C", "mix_name": "Original Mix"},
        ]

        result = sync_playlist(mock_spotify, mock_beatport, "sp_pl_1", "Test")

        assert result["matched"] == 2  # only 2 unique
        mock_beatport.add_tracks_to_playlist.assert_called_once_with(99, [101, 103])

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_batches_large_playlists(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        """Tracks are added in batches of 50."""
        tracks = [
            {"spotify_id": f"sp{i}", "name": f"Track {i}", "artists": [f"Artist {i}"]}
            for i in range(120)
        ]
        mock_spotify.get_playlist_tracks.return_value = tracks
        mock_match.side_effect = [
            {"id": i, "name": f"Track {i}", "mix_name": ""} for i in range(120)
        ]

        result = sync_playlist(mock_spotify, mock_beatport, "sp_pl_1", "Test")

        assert result["matched"] == 120
        assert result["added"] == 120
        # Should be 3 calls: 50 + 50 + 20
        assert mock_beatport.add_tracks_to_playlist.call_count == 3
        calls = mock_beatport.add_tracks_to_playlist.call_args_list
        assert len(calls[0][0][1]) == 50
        assert len(calls[1][0][1]) == 50
        assert len(calls[2][0][1]) == 20

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_saves_unmatched_tracks(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        mock_match.side_effect = [None, None, None]

        sync_playlist(mock_spotify, mock_beatport, "sp_pl_1", "Test")

        mock_save_um.assert_called_once()
        saved = mock_save_um.call_args[0][0]
        assert "Test" in saved
        assert len(saved["Test"]) == 3

    @patch("src.sync.save_unmatched")
    @patch("src.sync.load_unmatched", return_value={})
    @patch("src.sync.match_track")
    def test_returns_new_playlist_id(self, mock_match, mock_load_um, mock_save_um, mock_spotify, mock_beatport):
        """Return dict contains newly created playlist ID, not the old one."""
        mock_match.return_value = {"id": 101, "name": "Track A", "mix_name": ""}
        mock_beatport.create_playlist.return_value = {"id": 555, "name": "New Playlist"}

        result = sync_playlist(
            mock_spotify, mock_beatport, "sp_pl_1", "Test", beatport_playlist_id=77,
        )

        assert result["beatport_playlist_id"] == 555
