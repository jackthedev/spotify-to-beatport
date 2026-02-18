"""Tests for CLI helper functions."""

from unittest.mock import MagicMock, patch

from src.cli import _parse_selection, _plural, _remove_playlists


class TestParseSelection:
    def test_valid_indices(self):
        assert _parse_selection("1,2,3", 5) == [0, 1, 2]

    def test_out_of_range_ignored(self):
        assert _parse_selection("1,10", 5) == [0]

    def test_zero_ignored(self):
        assert _parse_selection("0,1", 3) == [0]

    def test_non_numeric_ignored(self):
        assert _parse_selection("a,2,b", 5) == [1]

    def test_spaces_around_numbers(self):
        assert _parse_selection(" 1 , 3 ", 5) == [0, 2]

    def test_empty_string(self):
        assert _parse_selection("", 5) == []

    def test_single_value(self):
        assert _parse_selection("2", 3) == [1]


class TestPlural:
    def test_singular(self):
        assert _plural(1, "playlist") == "1 playlist"

    def test_plural(self):
        assert _plural(3, "playlist") == "3 playlists"

    def test_zero(self):
        assert _plural(0, "playlist") == "0 playlists"


class TestRemovePlaylists:
    @patch("src.cli.save_playlists")
    @patch("src.cli.load_playlists")
    @patch("src.cli.clear_playlist_cache")
    @patch("click.prompt", return_value="1")
    def test_remove_synced_deletes_from_beatport(self, mock_prompt, mock_clear, mock_load, mock_save):
        mock_load.return_value = [
            {"spotify_id": "sp1", "spotify_name": "Playlist A",
             "beatport_playlist_name": "[Spotify Sync] Playlist A", "beatport_playlist_id": 99},
        ]
        beatport = MagicMock()

        result = _remove_playlists(beatport)

        assert result is True
        beatport.delete_playlist.assert_called_once_with(99)
        mock_clear.assert_called_once_with("sp1")
        mock_save.assert_called_once_with([])

    @patch("src.cli.save_playlists")
    @patch("src.cli.load_playlists")
    @patch("src.cli.clear_playlist_cache")
    @patch("click.prompt", return_value="c")
    def test_cancel_returns_false(self, mock_prompt, mock_clear, mock_load, mock_save):
        mock_load.return_value = [
            {"spotify_id": "sp1", "spotify_name": "Playlist A",
             "beatport_playlist_name": "[Spotify Sync] Playlist A", "beatport_playlist_id": None},
        ]

        result = _remove_playlists(MagicMock())

        assert result is False
        mock_save.assert_not_called()

    @patch("src.cli.load_playlists", return_value=[])
    def test_empty_playlists(self, mock_load):
        result = _remove_playlists(MagicMock())
        assert result is False

    @patch("src.cli.save_playlists")
    @patch("src.cli.load_playlists")
    @patch("src.cli.clear_playlist_cache")
    @patch("click.prompt", return_value="1")
    def test_remove_unsynced_skips_beatport_delete(self, mock_prompt, mock_clear, mock_load, mock_save):
        mock_load.return_value = [
            {"spotify_id": "sp1", "spotify_name": "Playlist A",
             "beatport_playlist_name": "[Spotify Sync] Playlist A", "beatport_playlist_id": None},
        ]
        beatport = MagicMock()

        result = _remove_playlists(beatport)

        assert result is True
        beatport.delete_playlist.assert_not_called()
        mock_clear.assert_called_once_with("sp1")
