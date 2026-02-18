"""CLI interface for spotify-beatport sync.

All user-facing commands are defined here. Uses Click for argument
parsing and interactive prompts. Rich output via src.ui helpers.
"""

import io
from datetime import datetime

import click

from .auth import ensure_authenticated, RateLimitError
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


def _plural(count: int, word: str) -> str:
    """Return '1 playlist' or '2 playlists'."""
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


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
    print_step("Loading your Spotify playlists...")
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
    print_info(f"\n{_plural(added, 'playlist')} added.")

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

    print_header(f"Sync — {_plural(len(playlists_to_sync), 'playlist')}")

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

    print_header("Summary")
    console.print(sync_results_table(summary))
    print_success("Sync complete!")
    log_buf.write("\nSync complete!\n")

    LOG_FILE.write_text(log_buf.getvalue())
    print_info(f"Log saved to {LOG_FILE}")


# --- Run (single-flow) ---

@cli.command()
@click.option("--pick", "-p", is_flag=True, default=False, help="Choose which saved playlist(s) to sync")
def run(pick):
    """Auth, add playlists if needed, and sync — all in one step."""
    try:
        _run_flow(pick)
    except RateLimitError as e:
        print_warning(f"\n{e}")
        print_info("Spotify Dev Mode has very aggressive rate limits.")
        print_info("Your progress has been saved — just run the command again later.")


def _run_flow(pick):
    """Inner flow for the run command, separated so RateLimitError is caught cleanly."""
    # 1. Validate all .env credentials
    get_credentials()

    # Wire rate-limit visibility so retries aren't silent
    def _visible_retry(wait):
        print_warning(f"Rate limited — retrying in {wait}s...")

    # --- Authentication (compact — just a status line, not a full section) ---
    spotify = _spotify_client()
    spotify.on_retry = _visible_retry
    if not ensure_authenticated(spotify):
        print_warning("Spotify token expired, re-authenticating...")
        delete_token("spotify")
        spotify = _spotify_client()
        spotify.authenticate()

    beatport = _beatport_client()
    beatport.on_retry = _visible_retry
    if not ensure_authenticated(beatport):
        print_warning("Beatport token expired, re-authenticating...")
        delete_token("beatport")
        beatport = _beatport_client()
        beatport.authenticate()

    print_info("[green]Spotify[/green] and [green]Beatport[/green] authenticated")

    # --- Playlists ---
    print_header("Playlists")
    saved = load_playlists()

    if not saved:
        print_info("No saved playlists — let's add some.")
        playlists_to_sync = _add_playlists(spotify)
        if not playlists_to_sync:
            return
    else:
        # Show saved playlists inline (no numbers — they're not selectable here)
        for p in saved:
            synced = p.get("beatport_playlist_id")
            tag = "[green]synced[/green]" if synced else "[dim]not synced[/dim]"
            print_info(f"  [dim]-[/dim] {p['spotify_name']}  {tag}")
        console.print()
        print_info("[bold]Actions[/bold]")
        print_info("  1. Sync all")
        print_info("  2. Add more playlists")
        choice = click.prompt("Choose", type=click.IntRange(1, 2), default=1)

        if choice == 1:
            playlists_to_sync = saved
        else:
            newly_added = _add_playlists(spotify)
            all_saved = load_playlists()
            if not all_saved:
                return

            # Let the user choose what to sync after adding
            if newly_added and len(all_saved) > len(newly_added):
                console.print()
                print_info(f"  1. Sync new only ({_plural(len(newly_added), 'playlist')})")
                print_info(f"  2. Sync all ({_plural(len(all_saved), 'playlist')})")
                sync_choice = click.prompt("Choose", type=click.IntRange(1, 2), default=1)
                playlists_to_sync = newly_added if sync_choice == 1 else all_saved
            else:
                playlists_to_sync = all_saved

    if not playlists_to_sync:
        return

    # --- Pick (if --pick flag and multiple playlists) ---
    if pick and len(playlists_to_sync) > 1:
        console.print()
        for i, p in enumerate(playlists_to_sync, 1):
            print_info(f"  {i}. {p['spotify_name']}")
        console.print()
        selection = click.prompt("Enter playlist number(s) to sync (comma-separated)", type=str)
        indices = _parse_selection(selection, len(playlists_to_sync))
        if not indices:
            print_warning("No valid playlists selected.")
            return
        playlists_to_sync = [playlists_to_sync[i] for i in indices]

    # --- Sync ---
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
