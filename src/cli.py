"""CLI interface for spotify-beatport sync.

All user-facing commands are defined here. Uses Click for argument
parsing and interactive prompts. Rich output via src.ui helpers.
"""

import io
from datetime import datetime

import click

from .auth import ensure_authenticated
from .config import get_credentials, load_playlists, save_playlists, load_unmatched, delete_token, LOG_FILE
from .spotify import SpotifyClient
from .beatport import BeatportClient
from .sync import sync_playlist
from .ui import (
    console, print_header, print_success, print_warning,
    print_info, print_step, playlist_table, status_table, unmatched_table,
    sync_results_table, SyncDisplay,
)

# Prefix added to Beatport playlist names so they're clearly from this tool
BP_PREFIX = "[Spotify Sync] "


def _spotify_client() -> SpotifyClient:
    """Build an authenticated Spotify client from .env credentials."""
    creds = get_credentials("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET")
    return SpotifyClient(creds["SPOTIFY_CLIENT_ID"], creds["SPOTIFY_CLIENT_SECRET"])


def _beatport_client() -> BeatportClient:
    """Build an authenticated Beatport client from .env credentials."""
    creds = get_credentials("BEATPORT_CLIENT_ID", "BEATPORT_USERNAME", "BEATPORT_PASSWORD")
    return BeatportClient(creds["BEATPORT_CLIENT_ID"], creds["BEATPORT_USERNAME"], creds["BEATPORT_PASSWORD"])


def _parse_selection(selection: str, max_index: int) -> list[int]:
    """Parse comma-separated 1-based indices into valid 0-based indices."""
    indices = []
    for part in selection.split(","):
        part = part.strip()
        if part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < max_index:
                indices.append(idx)
    return indices


@click.group()
def cli():
    """Sync Spotify playlists to Beatport."""
    pass


# --- Auth commands ---

@cli.group()
def auth():
    """Authenticate with Spotify or Beatport."""
    pass


@auth.command("spotify")
def auth_spotify():
    """Authenticate with Spotify (opens browser)."""
    delete_token("spotify")
    client = _spotify_client()
    client.authenticate()
    print_success("Spotify authenticated.")


@auth.command("beatport")
def auth_beatport():
    """Authenticate with Beatport (uses username/password from .env)."""
    delete_token("beatport")
    client = _beatport_client()
    client.authenticate()
    print_success("Beatport authenticated.")


# --- Add playlists ---

def _add_playlists(spotify: SpotifyClient) -> list[dict]:
    """Interactive playlist selection flow. Returns newly added mappings."""
    display_name, playlists = spotify.get_playlists()

    if not playlists:
        print_warning("No playlists found on your Spotify account.")
        return []

    print_header(f"{display_name}'s Spotify Playlists")
    console.print(playlist_table(playlists))
    console.print()

    selection = click.prompt(
        "Enter playlist numbers to sync (comma-separated, e.g. 1,3,5)",
        type=str,
    )

    indices = _parse_selection(selection, len(playlists))
    if not indices:
        print_warning("No valid playlists selected.")
        return []

    existing = load_playlists()
    existing_ids = {p["spotify_id"] for p in existing}

    added = 0
    for idx in indices:
        p = playlists[idx]
        if p["id"] in existing_ids:
            print_warning(f"Already saved: {p['name']}")
            continue

        existing.append({
            "spotify_id": p["id"],
            "spotify_name": p["name"],
            "beatport_playlist_name": f"{BP_PREFIX}{p['name']}",
            "beatport_playlist_id": None,
        })
        added += 1
        print_success(f"Added: {p['name']}")

    save_playlists(existing)
    print_info(f"\n{added} playlist(s) added.")

    # Return the newly added mappings
    selected_ids = {playlists[i]["id"] for i in indices}
    return [p for p in load_playlists() if p["spotify_id"] in selected_ids]


# --- Remove playlists ---

@cli.command()
def remove():
    """Remove a saved playlist mapping."""
    playlists = load_playlists()
    if not playlists:
        print_warning("No saved playlists.")
        return

    print_header("Saved Playlist Mappings")
    for i, p in enumerate(playlists, 1):
        print_info(f"  {i}. {p['spotify_name']} -> {p['beatport_playlist_name']}")

    selection = click.prompt("\nEnter number(s) to remove (comma-separated)", type=str)
    to_remove = set(_parse_selection(selection, len(playlists)))

    remaining = [p for i, p in enumerate(playlists) if i not in to_remove]
    save_playlists(remaining)
    print_success(f"Removed {len(to_remove)} mapping(s).")


# --- Status ---

@cli.command()
def status():
    """Show saved playlist mappings."""
    playlists = load_playlists()
    if not playlists:
        print_warning("No saved playlists. Run `spotify-beatport run` to get started.")
        return

    print_header("Playlist Mappings")
    console.print(status_table(playlists))


# --- Sync ---

def _run_sync(playlists_to_sync: list[dict], spotify: SpotifyClient | None = None, beatport: BeatportClient | None = None):
    """Sync the given playlist mappings to Beatport.

    Creates fresh API clients (unless provided), syncs each playlist,
    updates stored Beatport playlist IDs, and writes a detailed log to sync.log.
    """
    if spotify is None:
        spotify = _spotify_client()
    if beatport is None:
        beatport = _beatport_client()

    all_playlists = load_playlists()
    log_buf = io.StringIO()
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_buf.write(f"Sync started at {timestamp}\n{'=' * 60}\n")

    names = [m["spotify_name"] for m in playlists_to_sync]
    display = SyncDisplay(names)
    display.start()

    # Wire rate-limit visibility into the live table
    active_name = None

    def _on_retry(wait):
        if active_name:
            display.set_status(active_name, f"rate limited, retrying in {wait}s")

    spotify.on_retry = _on_retry
    beatport.on_retry = _on_retry

    summary = []
    try:
        for mapping in playlists_to_sync:
            name = mapping["spotify_name"]
            active_name = name
            display.begin_playlist(name)
            log_buf.write(f"\n{name}\n{'=' * 60}\n")

            result = sync_playlist(
                spotify=spotify,
                beatport=beatport,
                spotify_playlist_id=mapping["spotify_id"],
                beatport_playlist_name=mapping["beatport_playlist_name"],
                beatport_playlist_id=mapping.get("beatport_playlist_id"),
                log_buf=log_buf,
                on_progress=lambda cur, tot, n=name: display.update_progress(n, cur, tot),
                on_status=lambda msg, n=name: display.set_status(n, msg),
            )

            display.finish_playlist(name)

            # Update the stored Beatport playlist ID for next sync
            for p in all_playlists:
                if p["spotify_id"] == mapping["spotify_id"]:
                    p["beatport_playlist_id"] = result["beatport_playlist_id"]

            summary.append({
                "name": name,
                "matched": result["matched"],
                "unmatched": result["unmatched"],
                "added": result["added"],
            })
            log_buf.write(f"  {result['matched']}/{result['matched'] + result['unmatched']} matched, {result['added']} added\n")
    finally:
        display.stop()

    save_playlists(all_playlists)
    console.print()
    console.print(sync_results_table(summary))
    print_success("\nSync complete!")
    log_buf.write("\nSync complete!\n")

    LOG_FILE.write_text(log_buf.getvalue())
    print_info(f"Log saved to {LOG_FILE}")


# --- Run (single-flow) ---

@cli.command()
@click.option("--pick", "-p", is_flag=True, default=False, help="Choose which saved playlist(s) to sync")
def run(pick):
    """Auth, add playlists if needed, and sync — all in one step."""
    # 1. Validate all .env credentials
    get_credentials()

    # 2. Authenticate Spotify
    print_step("Checking Spotify auth...")
    spotify = _spotify_client()
    if not ensure_authenticated(spotify):
        print_warning("Spotify token expired, re-authenticating...")
        delete_token("spotify")
        spotify = _spotify_client()
        spotify.authenticate()
    print_success("Spotify ready.")

    # 3. Authenticate Beatport
    print_step("Checking Beatport auth...")
    beatport = _beatport_client()
    if not ensure_authenticated(beatport):
        print_warning("Beatport token expired, re-authenticating...")
        delete_token("beatport")
        beatport = _beatport_client()
        beatport.authenticate()
    print_success("Beatport ready.")

    # 4. Load saved playlists — offer to add more or start fresh
    playlists_to_sync = load_playlists()
    if not playlists_to_sync:
        print_info("\nNo saved playlists — let's add some.")
        playlists_to_sync = _add_playlists(spotify)
        if not playlists_to_sync:
            return
    else:
        print_info(f"\n[bold]{len(playlists_to_sync)}[/bold] saved playlist(s)")
        print_info("  1. Sync now")
        print_info("  2. View saved playlists")
        print_info("  3. Add more playlists")
        choice = click.prompt("Choose", type=click.IntRange(1, 3), default=1)
        if choice == 2:
            console.print(status_table(playlists_to_sync))
            if not click.confirm("\nSync these?", default=True):
                return
        elif choice == 3:
            _add_playlists(spotify)
            playlists_to_sync = load_playlists()
            if not playlists_to_sync:
                return

    # 5. If --pick and multiple playlists, show picker
    if pick and len(playlists_to_sync) > 1:
        print_header("Saved Playlists")
        for i, p in enumerate(playlists_to_sync, 1):
            print_info(f"  {i}. {p['spotify_name']}")
        console.print()
        selection = click.prompt("Enter playlist number(s) to sync (comma-separated)", type=str)
        indices = _parse_selection(selection, len(playlists_to_sync))
        if not indices:
            print_warning("No valid playlists selected.")
            return
        playlists_to_sync = [playlists_to_sync[i] for i in indices]

    # 6. Sync
    _run_sync(playlists_to_sync, spotify=spotify, beatport=beatport)


# --- Unmatched ---

@cli.command()
def unmatched():
    """Show tracks that couldn't be matched on Beatport."""
    data = load_unmatched()
    if not data:
        print_warning("No unmatched tracks recorded. Run `spotify-beatport run` first.")
        return

    total = 0
    for playlist_name, tracks in data.items():
        if not tracks:
            continue
        console.print(unmatched_table(playlist_name, tracks))
        total += len(tracks)

    print_info(f"\nTotal unmatched: [yellow]{total}[/yellow]")
