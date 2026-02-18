"""Tests for CLI helper functions."""

from src.cli import _parse_selection, _plural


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
