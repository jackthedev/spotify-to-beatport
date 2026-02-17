"""Track matching: find Beatport equivalents for Spotify tracks.

Strategy: search by first artist name + track name, then score by mix type.
"""

import re
import unicodedata

from .beatport import BeatportClient


def match_track(
    spotify_track: dict,
    beatport: BeatportClient,
) -> dict | None:
    """Find a Beatport track matching the Spotify track.

    Searches by artist name + track name, scores by mix type.
    Returns the Beatport track dict, or None if not found.
    """
    original_name = spotify_track.get("name", "")
    track_name, mix_hint = _parse_track_name(original_name)
    # Use only the first artist for search to avoid over-constraining
    artists = spotify_track.get("artists", [])
    artist_name = artists[0] if artists else ""

    if not track_name or not artist_name:
        return None

    # Strip accents for search — Beatport doesn't index diacritics
    search_name = _strip_accents(track_name)
    search_artist = _strip_accents(artist_name)

    results = beatport.search_tracks(name=search_name, artist_name=search_artist)
    if not results:
        return None

    # Pick the best match, skipping territory-restricted tracks
    ranked = _ranked_matches(results, track_name, artists, mix_hint)
    for candidate in ranked:
        if beatport.is_track_available(candidate["id"]):
            return candidate
    return None


def _parse_track_name(name: str) -> tuple[str, str | None]:
    """Parse a Spotify track name into (clean_name, mix_hint).

    Splits out mix/remix suffixes for Beatport search while preserving
    the hint for matching the right version.

    Examples:
        "Track A - Artist B Remix"         -> ("Track A", "artist b remix")
        "Track A (feat. X) - Extended Mix" -> ("Track A", "extended mix")
        "Track A (Artist B Remix)"         -> ("Track A", "artist b remix")
        "Track A"                          -> ("Track A", None)
    """
    mix_hint = None

    # Split on " - " separator — everything after is mix/remix info
    dash_match = re.search(r"\s+-\s+(.+)$", name)
    if dash_match:
        base = name[:dash_match.start()]
        suffix = dash_match.group(1).strip()
        # Strip bracket tags like "[Full Length Version]" from the suffix
        hint = re.sub(r"\s*\[.*?\]", "", suffix).strip()
        # Strip outer parens: "(Artist B Remix)" -> "Artist B Remix"
        hint = re.sub(r"^[\(\[]+", "", hint)
        hint = re.sub(r"[\)\]]+$", "", hint)
        hint = hint.strip()
        if hint:
            mix_hint = hint.lower()
    else:
        base = name
        # Check for parenthesized mix at end: "Track A (Artist B Remix)"
        paren_match = re.search(
            r"\(([^)]*(?:remix|mix|edit|version|dub)[^)]*)\)\s*$",
            name, re.IGNORECASE,
        )
        if paren_match:
            mix_hint = paren_match.group(1).strip().lower()

    # Clean the base name for search
    clean = re.sub(r"\s*[\(\[]feat\..*?[\)\]]", "", base, flags=re.IGNORECASE)
    clean = re.sub(r"\s*\[.*?\]", "", clean)
    clean = re.sub(
        r"\s*\([^)]*(?:remix|mix|edit|version|dub)[^)]*\)\s*$",
        "", clean, flags=re.IGNORECASE,
    )

    return clean.strip(), mix_hint


def _extract_mix_hint(name: str) -> str | None:
    """Extract mix/remix info from a Spotify track name."""
    _, hint = _parse_track_name(name)
    return hint


def _clean_track_name(name: str) -> str:
    """Remove common suffixes for Beatport search."""
    clean, _ = _parse_track_name(name)
    return clean


def _strip_accents(text: str) -> str:
    """Remove diacritics/accents: è -> e, ë -> e, etc."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def _normalise(text: str) -> str:
    """Lowercase, strip accents, and collapse non-alphanumeric to single spaces."""
    text = _strip_accents(text.lower())
    # Collapse non-alphanumeric chars to spaces
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return text


def _words_subset(a: str, b: str) -> bool:
    """Check if all words from the shorter string appear in the longer.

    Compares whole words only, so partial matches are avoided.
    """
    a_words = set(a.split())
    b_words = set(b.split())
    shorter, longer = (a_words, b_words) if len(a_words) <= len(b_words) else (b_words, a_words)
    return bool(shorter) and shorter <= longer


def _names_match(spotify_name: str, beatport_name: str) -> bool:
    """Check if a Spotify track name matches a Beatport track name."""
    a = _normalise(spotify_name)
    b = _normalise(beatport_name)
    if a == b:
        return True
    return _words_subset(a, b)


def _any_artist_overlap(sp_artists: list[str], bp_artists: list[str]) -> bool:
    """Check if any Spotify artist matches any Beatport artist.

    Uses word-level matching so "DJ Artist A" matches "Artist A" and
    "Artist A vs. Artist B" matches "Artist A vs Artist B".
    """
    for sp_a in sp_artists:
        sp_norm = _normalise(sp_a)
        for bp_a in bp_artists:
            bp_norm = _normalise(bp_a)
            if sp_norm == bp_norm or _words_subset(sp_norm, bp_norm):
                return True
    return False


def _ranked_matches(
    results: list[dict],
    track_name: str,
    artists: list[str],
    mix_hint: str | None,
) -> list[dict]:
    """Return Beatport results ranked by match quality (best first).

    Filters by name/artist match and mix type, scores by mix preference.
    Returns a list so callers can skip territory-restricted tracks.
    """
    track_lower = track_name.lower()

    candidates = []

    for result in results:
        bp_name = result.get("name", "").lower()
        bp_artists = result.get("artists", [])
        mix_name = result.get("mix_name", "").lower()

        # Name must be a close match (whole-word comparison)
        if not _names_match(track_lower, bp_name):
            continue

        # At least one artist should overlap
        if not _any_artist_overlap(artists, bp_artists):
            continue

        # Score the candidate
        score = _score_mix(mix_name, mix_hint)
        candidates.append((score, result))

    if not candidates:
        return []

    candidates.sort(key=lambda x: x[0], reverse=True)
    return [c[1] for c in candidates]


def _score_mix(mix_name: str, mix_hint: str | None) -> int:
    """Score a Beatport mix_name based on what the user wants.

    If mix_hint is set (Spotify name had a specific remix/mix), try to match it.
    Otherwise default to preferring Original > Extended > other.
    """
    if mix_hint:
        # User picked a specific mix on Spotify — match it
        # Exact match
        if mix_hint == mix_name:
            return 20
        # One contains the other (handles "Extended Mix" matching "Extended Club Mix", etc.)
        if mix_hint in mix_name or mix_name in mix_hint:
            return 15
        # Check if key distinctive words overlap between hint and candidate
        hint_words = set(mix_hint.split())
        mix_words = set(mix_name.split())
        # Remove common filler words for comparison
        filler = {"mix", "remix", "extended", "original", "edit", "version", "the", "a"}
        hint_key = hint_words - filler
        mix_key = mix_words - filler
        if hint_key and mix_key and hint_key & mix_key:
            return 12
        # No match to the hint — this is probably a wrong remix
        # Still allow it but score low (better than nothing)
        return -5
    else:
        # No mix hint — user just wants the standard DJ version
        # Scoring tiers: original (10) > extended (8) > partial "original" (2) > neutral (0) > remix (-5)
        if "original mix" in mix_name:
            return 10
        if "extended mix" in mix_name or mix_name == "extended":
            return 8
        if "original" in mix_name:
            return 2
        # Penalise remixes/edits when user didn't ask for one
        if "remix" in mix_name or "edit" in mix_name or "version" in mix_name:
            return -5
        # Neutral — could be a named mix like "Club Mix"
        return 0
