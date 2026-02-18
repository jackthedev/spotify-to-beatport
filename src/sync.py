"""Sync orchestrator: ties Spotify, Beatport, and matcher together."""

import io
from typing import Callable

from .beatport import BeatportClient
from .config import save_unmatched, load_unmatched, load_track_cache, save_track_cache
from .matcher import match_track
from .spotify import SpotifyClient


def _log(msg: str, log_buf: io.StringIO | None):
    """Append to the log buffer (file only, not console)."""
    if log_buf is not None:
        log_buf.write(msg + "\n")


def get_tracks_with_cache(
    spotify: SpotifyClient,
    spotify_playlist_id: str,
    current_snapshot_id: str,
    on_status: Callable[[str], None] | None = None,
) -> tuple[list[dict], bool]:
    """Fetch tracks, using cache when the playlist hasn't changed.

    Returns (tracks, from_cache). Compares current_snapshot_id against
    the cached value — on match, returns cached tracks with zero API calls.
    """
    cache = load_track_cache()
    cached = cache.get(spotify_playlist_id)

    if cached and current_snapshot_id and cached.get("snapshot_id") == current_snapshot_id:
        return cached["tracks"], True

    # Cache miss — fetch from Spotify
    if on_status:
        on_status("Fetching tracks from Spotify...")
    tracks = spotify.get_playlist_tracks(spotify_playlist_id)

    # Update cache
    cache[spotify_playlist_id] = {
        "snapshot_id": current_snapshot_id,
        "tracks": tracks,
    }
    save_track_cache(cache)
    return tracks, False


def sync_playlist(
    spotify: SpotifyClient | None,
    beatport: BeatportClient,
    spotify_playlist_id: str,
    beatport_playlist_name: str,
    beatport_playlist_id: int | None = None,
    log_buf: io.StringIO | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    on_status: Callable[[str], None] | None = None,
    cached_tracks: list[dict] | None = None,
) -> dict:
    """Sync a single Spotify playlist to Beatport.

    Deletes the existing Beatport playlist and recreates it fresh each sync.
    This guarantees no dupes and no stale tracks.

    on_progress(current, total) is called after each track is processed.
    on_status(message) is called with live status updates.
    """
    def _status(msg: str):
        if on_status:
            on_status(msg)

    # 1. Use cached tracks or fetch from Spotify
    if cached_tracks is not None:
        sp_tracks = cached_tracks
    elif spotify is not None:
        _status("Fetching tracks from Spotify...")
        sp_tracks = spotify.get_playlist_tracks(spotify_playlist_id)
    else:
        raise ValueError("Either spotify client or cached_tracks must be provided")
    _log(f"Found {len(sp_tracks)} tracks on Spotify", log_buf)

    # 2. Delete existing Beatport playlist if it exists
    if beatport_playlist_id:
        _status("Deleting old Beatport playlist...")
        try:
            beatport.delete_playlist(beatport_playlist_id)
            _log(f"Deleted old Beatport playlist (id={beatport_playlist_id})", log_buf)
        except Exception as e:
            _log(f"Could not delete old playlist (id={beatport_playlist_id}): {e}", log_buf)

    # 3. Create fresh Beatport playlist
    _status("Creating Beatport playlist...")
    created = beatport.create_playlist(beatport_playlist_name)
    bp_playlist_id = created["id"]
    _log(f"Created Beatport playlist: {beatport_playlist_name} (id={bp_playlist_id})", log_buf)

    # 4. Match each Spotify track
    matched_ids = []
    seen_bp_ids = set()  # Prevent duplicate Beatport tracks
    unmatched_tracks = []

    for i, sp_track in enumerate(sp_tracks):
        artist_str = ", ".join(sp_track["artists"])
        _status(f"Searching: {artist_str} - {sp_track['name']}")
        bp_track = match_track(sp_track, beatport)

        if bp_track:
            bp_id = bp_track["id"]
            mix_label = bp_track.get("mix_name", "")
            mix_str = f" ({mix_label})" if mix_label else ""
            if bp_id in seen_bp_ids:
                _log(f"  {artist_str} - {sp_track['name']}... matched{mix_str} (skipped - already in playlist)", log_buf)
            else:
                _log(f"  {artist_str} - {sp_track['name']}... matched{mix_str}", log_buf)
                matched_ids.append(bp_id)
                seen_bp_ids.add(bp_id)
        else:
            _log(f"  {artist_str} - {sp_track['name']}... not found", log_buf)
            unmatched_tracks.append({
                "name": sp_track["name"],
                "artists": sp_track["artists"],
                "spotify_id": sp_track["spotify_id"],
            })

        if on_progress:
            on_progress(i + 1, len(sp_tracks))

    # 5. Add all matched tracks to the fresh playlist
    _status(f"Adding {len(matched_ids)} tracks to Beatport...")
    added = 0
    if matched_ids:
        batch_size = 50
        for i in range(0, len(matched_ids), batch_size):
            batch = matched_ids[i : i + batch_size]
            beatport.add_tracks_to_playlist(bp_playlist_id, batch)
            added += len(batch)

    # 6. Save unmatched tracks
    all_unmatched = load_unmatched()
    all_unmatched[beatport_playlist_name] = unmatched_tracks
    save_unmatched(all_unmatched)

    return {
        "beatport_playlist_id": bp_playlist_id,
        "matched": len(matched_ids),
        "unmatched": len(unmatched_tracks),
        "added": added,
        "unmatched_tracks": unmatched_tracks,
    }
