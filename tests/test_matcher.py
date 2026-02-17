"""Tests for the track matching module."""

from unittest.mock import MagicMock

from src.matcher import (
    match_track,
    _parse_track_name,
    _clean_track_name,
    _extract_mix_hint,
    _normalise,
    _strip_accents,
    _names_match,
    _any_artist_overlap,
    _score_mix,
    _ranked_matches,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _spotify_track(name="Track A", artists=None):
    return {
        "name": name,
        "artists": artists or ["Artist A"],
        "spotify_id": "sp123",
    }


def _bp_track(id=1, name="Track A", artists=None, mix_name="Extended Mix"):
    return {
        "id": id,
        "name": name,
        "artists": artists or ["Artist A"],
        "mix_name": mix_name,
    }


# ---------------------------------------------------------------------------
# Name matching (match_track)
# ---------------------------------------------------------------------------

class TestMatchTrackNameSearch:
    def test_territory_restricted_skipped(self):
        """If the top candidate is territory-restricted, fall through to the next."""
        bp = MagicMock()
        bp.search_tracks.return_value = [
            _bp_track(id=1, name="Track A", mix_name="Original Mix"),
            _bp_track(id=2, name="Track A", mix_name="Extended Mix"),
        ]
        # First track restricted, second available
        bp.is_track_available.side_effect = [False, True]

        result = match_track(_spotify_track(), bp)

        assert result["id"] == 2

    def test_no_search_results(self):
        bp = MagicMock()
        bp.search_tracks.return_value = []

        result = match_track(_spotify_track(), bp)

        assert result is None

    def test_no_artist_returns_none(self):
        result = match_track(_spotify_track(artists=[]), MagicMock())
        assert result is None


# ---------------------------------------------------------------------------
# _clean_track_name
# ---------------------------------------------------------------------------

class TestCleanTrackName:
    def test_removes_dash_suffix(self):
        assert _clean_track_name("Track A - Extended Mix") == "Track A"

    def test_removes_feat_parens(self):
        assert _clean_track_name("Track A (feat. Someone)") == "Track A"

    def test_removes_feat_brackets(self):
        assert _clean_track_name("Track A [feat. Someone]") == "Track A"

    def test_removes_remix_parens(self):
        assert _clean_track_name("Track A (Artist B Remix)") == "Track A"

    def test_removes_dash_and_brackets(self):
        result = _clean_track_name("Track A - (Artist B Remix) [Full Length Version]")
        assert result == "Track A"

    def test_plain_name_unchanged(self):
        assert _clean_track_name("Track A") == "Track A"

    def test_removes_bracket_tags(self):
        assert _clean_track_name("Track A [Show 099]") == "Track A"

    def test_removes_bracket_tags_with_dash_suffix(self):
        assert _clean_track_name("Track A [Show 099] - Original Mix") == "Track A"

    def test_strips_whitespace(self):
        assert _clean_track_name("  Track A  ") == "Track A"


# ---------------------------------------------------------------------------
# _extract_mix_hint
# ---------------------------------------------------------------------------

class TestExtractMixHint:
    def test_dash_remix(self):
        assert _extract_mix_hint("Track A - Artist B Remix") == "artist b remix"

    def test_dash_extended_mix(self):
        assert _extract_mix_hint("Track A - Extended Mix") == "extended mix"

    def test_dash_multi_word_mix(self):
        assert _extract_mix_hint("Track A - Artist B & Artist C Extended Mix") == "artist b & artist c extended mix"

    def test_dash_with_parens(self):
        result = _extract_mix_hint("Track A - (Artist B Remix)")
        assert result == "artist b remix"

    def test_dash_with_parens_and_brackets(self):
        result = _extract_mix_hint("Track A - (Artist B Remix) [Full Length Version]")
        assert result == "artist b remix"

    def test_dash_edit(self):
        assert _extract_mix_hint("Track A - Artist B Edit") == "artist b edit"

    def test_parenthesized_remix_at_end(self):
        assert _extract_mix_hint("Track A (Artist B Remix)") == "artist b remix"

    def test_no_hint(self):
        assert _extract_mix_hint("Track A") is None

    def test_plain_track_name(self):
        assert _extract_mix_hint("Another Track") is None


# ---------------------------------------------------------------------------
# _normalise
# ---------------------------------------------------------------------------

class TestNormalise:
    def test_lowercases(self):
        assert _normalise("Hello World") == "hello world"

    def test_strips_accents(self):
        assert _normalise("caf\u00e9") == "cafe"

    def test_collapses_punctuation(self):
        assert _normalise("hello--world!") == "hello world"

    def test_strips_leading_trailing(self):
        assert _normalise("  hello  ") == "hello"

    def test_mixed(self):
        assert _normalise("Tëst Träck!") == "test track"


# ---------------------------------------------------------------------------
# _strip_accents
# ---------------------------------------------------------------------------

class TestStripAccents:
    def test_strips_diacritics(self):
        assert _strip_accents("Ärtist") == "Artist"

    def test_preserves_case(self):
        assert _strip_accents("Café") == "Cafe"

    def test_no_accents_unchanged(self):
        assert _strip_accents("Hello") == "Hello"


# ---------------------------------------------------------------------------
# _names_match
# ---------------------------------------------------------------------------

class TestNamesMatch:
    def test_exact_match(self):
        assert _names_match("Track A", "Track A") is True

    def test_case_insensitive(self):
        assert _names_match("track a", "TRACK A") is True

    def test_word_containment_shorter_in_longer(self):
        assert _names_match("Track", "Track Extended") is True

    def test_word_containment_longer_in_shorter(self):
        assert _names_match("Track Extended", "Track") is True

    def test_no_partial_word_match(self):
        # "Sun" must NOT match "Sunset Park"
        assert _names_match("Sun", "Sunset Park") is False

    def test_accent_normalisation(self):
        assert _names_match("Caf\u00e9", "Cafe") is True

    def test_multi_word_all_must_match(self):
        assert _names_match("Lost In The Sun", "Lost In The Sun") is True

    def test_multi_word_partial_fails(self):
        assert _names_match("Lost Nowhere", "Lost In The Sun") is False


# ---------------------------------------------------------------------------
# _any_artist_overlap
# ---------------------------------------------------------------------------

class TestAnyArtistOverlap:
    def test_exact_match(self):
        assert _any_artist_overlap(["Artist A"], ["Artist A"]) is True

    def test_case_insensitive(self):
        assert _any_artist_overlap(["artist a"], ["ARTIST A"]) is True

    def test_no_overlap(self):
        assert _any_artist_overlap(["Artist A"], ["Artist B"]) is False

    def test_dj_prefix_matches(self):
        assert _any_artist_overlap(["DJ Artist A"], ["Artist A"]) is True

    def test_dj_prefix_reverse(self):
        assert _any_artist_overlap(["Artist A"], ["DJ Artist A"]) is True

    def test_accent_normalised(self):
        assert _any_artist_overlap(["Ärtist A"], ["Artist A"]) is True

    def test_vs_punctuation(self):
        assert _any_artist_overlap(["Artist A vs. Artist B"], ["Artist A vs Artist B"]) is True

    def test_multiple_artists_one_matches(self):
        assert _any_artist_overlap(["Artist A", "Artist B"], ["Artist A & Artist B"]) is True

    def test_no_partial_word(self):
        assert _any_artist_overlap(["Art"], ["Artist A"]) is False


# ---------------------------------------------------------------------------
# _score_mix
# ---------------------------------------------------------------------------

class TestScoreMix:
    # --- No mix hint (user just wants standard version) ---

    def test_no_hint_original_mix(self):
        assert _score_mix("original mix", None) == 10

    def test_no_hint_extended_mix(self):
        assert _score_mix("extended mix", None) == 8

    def test_no_hint_extended_alone(self):
        assert _score_mix("extended", None) == 8

    def test_no_hint_original_alone(self):
        assert _score_mix("original", None) == 2

    def test_no_hint_remix_penalised(self):
        assert _score_mix("artist remix", None) == -5

    def test_no_hint_edit_penalised(self):
        assert _score_mix("someone edit", None) == -5

    def test_no_hint_neutral_mix(self):
        assert _score_mix("club mix", None) == 0

    # --- With mix hint (user wants a specific mix) ---

    def test_hint_exact_match(self):
        assert _score_mix("artist b remix", "artist b remix") == 20

    def test_hint_containment(self):
        assert _score_mix("extended club mix", "club mix") == 15

    def test_hint_reverse_containment(self):
        assert _score_mix("club mix", "extended club mix") == 15

    def test_hint_keyword_overlap(self):
        assert _score_mix("artist b extended remix", "artist b remix") == 12

    def test_hint_no_match_penalised(self):
        assert _score_mix("original mix", "artist b remix") == -5

    def test_hint_wrong_remix_penalised(self):
        assert _score_mix("alpha remix", "beta remix") == -5


# ---------------------------------------------------------------------------
# _ranked_matches
# ---------------------------------------------------------------------------

class TestRankedMatches:
    def test_filters_wrong_names(self):
        results = [_bp_track(id=1, name="Wrong Track", mix_name="Original Mix")]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], None)
        assert ranked == []

    def test_filters_wrong_artists(self):
        results = [_bp_track(id=1, name="Track A", artists=["Wrong Artist"], mix_name="Original Mix")]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], None)
        assert ranked == []

    def test_no_hint_ranks_original_above_live(self):
        """Without a hint, Original Mix is preferred but Live is still included."""
        results = [
            _bp_track(id=1, name="Track A", mix_name="Live"),
            _bp_track(id=2, name="Track A", mix_name="Original Mix"),
        ]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], None)
        assert len(ranked) == 2
        assert ranked[0]["id"] == 2  # Original Mix ranked first

    def test_hint_live_ranks_live_first(self):
        """With a 'live' hint, the Live version should rank first."""
        results = [
            _bp_track(id=1, name="Track A", mix_name="Original Mix"),
            _bp_track(id=2, name="Track A", mix_name="Live"),
        ]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], "live")
        assert ranked[0]["id"] == 2

    def test_hint_acappella_ranks_acappella_first(self):
        results = [
            _bp_track(id=1, name="Track A", mix_name="Original Mix"),
            _bp_track(id=2, name="Track A", mix_name="Acappella"),
        ]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], "acappella")
        assert ranked[0]["id"] == 2

    def test_hint_radio_edit_ranks_radio_edit_first(self):
        results = [
            _bp_track(id=1, name="Track A", mix_name="Original Mix"),
            _bp_track(id=2, name="Track A", mix_name="Radio Edit"),
        ]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], "radio edit")
        assert ranked[0]["id"] == 2

    def test_ranks_original_above_remix(self):
        results = [
            _bp_track(id=1, name="Track A", mix_name="Someone Remix"),
            _bp_track(id=2, name="Track A", mix_name="Original Mix"),
        ]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], None)
        assert ranked[0]["id"] == 2  # Original Mix should be first

    def test_ranks_by_hint_match(self):
        results = [
            _bp_track(id=1, name="Track A", mix_name="Original Mix"),
            _bp_track(id=2, name="Track A", mix_name="Artist B Remix"),
        ]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], "artist b remix")
        assert ranked[0]["id"] == 2  # Hint-matching remix should be first

    def test_empty_results(self):
        assert _ranked_matches([], "Track A", ["Artist A"], None) == []

    def test_artist_overlap_case_insensitive(self):
        results = [_bp_track(id=1, name="Track A", artists=["artist a"], mix_name="Original Mix")]
        ranked = _ranked_matches(results, "Track A", ["Artist A"], None)
        assert len(ranked) == 1


# ---------------------------------------------------------------------------
# _parse_track_name
# ---------------------------------------------------------------------------

class TestParseTrackName:
    def test_dash_remix(self):
        clean, hint = _parse_track_name("Track A - Artist B Remix")
        assert clean == "Track A"
        assert hint == "artist b remix"

    def test_paren_remix(self):
        clean, hint = _parse_track_name("Track A (Artist B Remix)")
        assert clean == "Track A"
        assert hint == "artist b remix"

    def test_plain_name(self):
        clean, hint = _parse_track_name("Track A")
        assert clean == "Track A"
        assert hint is None

    def test_feat_stripped_from_base(self):
        clean, hint = _parse_track_name("Track A (feat. Someone) - Extended Mix")
        assert clean == "Track A"
        assert hint == "extended mix"

    def test_brackets_stripped_from_base(self):
        clean, hint = _parse_track_name("Track A [Show 099] - Original Mix")
        assert clean == "Track A"
        assert hint == "original mix"
