"""CLI interface for spotify-beatport sync.

All user-facing commands are defined here. Uses Click for argument
parsing and interactive prompts.
"""

import io
from datetime import datetime

import click

from .config import get_credentials, load_playlists, save_playlists, load_unmatched, delete_token, LOG_FILE
from .spotify import SpotifyClient
from .beatport import BeatportClient
from .sync import sync_playlist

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


@click.group()
def cli():
    """Sync Spotify playlists to Beatport for DJ practice."""
    pass


# --- Auth commands ---

@cli.group()
def auth():
    """Authenticate with Spotify or Beatport."""
    pass


@auth.command("spotify")
def auth_spotify():
    """Authenticate with Spotify (opens browser)."""
    # Clear old token so we get a completely fresh one
    delete_token("spotify")
    client = _spotify_client()
    client.authenticate()


@auth.command("beatport")
def auth_beatport():
    """Authenticate with Beatport (uses username/password from .env)."""
    # Clear old token so we get a completely fresh one
    delete_token("beatport")
    client = _beatport_client()
    client.authenticate()


# --- Add playlists ---

@cli.command()
def add():
    """Select Spotify playlists to sync to Beatport."""
    spotify = _spotify_client()
    display_name, playlists = spotify.get_playlists()

    if not playlists:
        click.echo("No playlists found on your Spotify account.")
        return

    # Display all user-owned playlists with track counts
    click.echo(f"\n{display_name.upper()}'S SPOTIFY PLAYLISTS:\n")
    for i, p in enumerate(playlists, 1):
        count = p.get("track_count", 0)
        click.echo(f"  {i:3d}. {p['name']}  [{count} TRACKS]")

    click.echo()
    selection = click.prompt(
        "Enter playlist numbers to sync (comma-separated, e.g. 1,3,5)",
        type=str,
    )

    # Parse comma-separated indices
    indices = []
    for part in selection.split(","):
        part = part.strip()
        if part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < len(playlists):
                indices.append(idx)

    if not indices:
        click.echo("No valid playlists selected.")
        return

    # Add new mappings, skip any already saved
    existing = load_playlists()
    existing_ids = {p["spotify_id"] for p in existing}

    added = 0
    for idx in indices:
        p = playlists[idx]
        if p["id"] in existing_ids:
            click.echo(f"  Already saved: {p['name']}")
            continue

        existing.append({
            "spotify_id": p["id"],
            "spotify_name": p["name"],
            "beatport_playlist_name": f"{BP_PREFIX}{p['name']}",
            "beatport_playlist_id": None,
        })
        added += 1
        click.echo(f"  Added: {p['name']}")

    save_playlists(existing)
    click.echo(f"\n{added} playlist(s) added.")

    # Auto-sync newly added playlists
    if added:
        click.echo("Syncing now...\n")
        newly_added = [
            p for p in load_playlists()
            if p["spotify_id"] in {playlists[i]["id"] for i in indices}
        ]
        _run_sync(newly_added)


# --- Remove playlists ---

@cli.command()
def remove():
    """Remove a saved playlist mapping."""
    playlists = load_playlists()
    if not playlists:
        click.echo("No saved playlists.")
        return

    click.echo("\nSaved playlist mappings:\n")
    for i, p in enumerate(playlists, 1):
        click.echo(f"  {i}. {p['spotify_name']} -> {p['beatport_playlist_name']}")

    selection = click.prompt("\nEnter number(s) to remove (comma-separated)", type=str)
    to_remove = set()
    for part in selection.split(","):
        part = part.strip()
        if part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < len(playlists):
                to_remove.add(idx)

    remaining = [p for i, p in enumerate(playlists) if i not in to_remove]
    save_playlists(remaining)
    click.echo(f"Removed {len(to_remove)} mapping(s).")


# --- Status ---

@cli.command()
def status():
    """Show saved playlist mappings."""
    playlists = load_playlists()
    if not playlists:
        click.echo("No saved playlists. Run `spotify-beatport add` to add some.")
        return

    click.echo("\nSaved playlist mappings:\n")
    for p in playlists:
        bp_id = p.get("beatport_playlist_id")
        synced = f"(Beatport ID: {bp_id})" if bp_id else "(not yet synced)"
        click.echo(f"  {p['spotify_name']} -> {p['beatport_playlist_name']} {synced}")


# --- Sync ---

def _run_sync(playlists_to_sync: list[dict]):
    """Sync the given playlist mappings to Beatport.

    Creates fresh API clients, syncs each playlist, updates stored
    Beatport playlist IDs, and writes a detailed log to sync.log.
    """
    spotify = _spotify_client()
    beatport = _beatport_client()

    all_playlists = load_playlists()
    log_buf = io.StringIO()
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_buf.write(f"Sync started at {timestamp}\n{'=' * 60}\n")

    for mapping in playlists_to_sync:
        click.echo(f"\n{mapping['spotify_name']}")
        log_buf.write(f"\n{mapping['spotify_name']}\n{'=' * 60}\n")

        result = sync_playlist(
            spotify=spotify,
            beatport=beatport,
            spotify_playlist_id=mapping["spotify_id"],
            beatport_playlist_name=mapping["beatport_playlist_name"],
            beatport_playlist_id=mapping.get("beatport_playlist_id"),
            log_buf=log_buf,
        )

        # Update the stored Beatport playlist ID for next sync
        for p in all_playlists:
            if p["spotify_id"] == mapping["spotify_id"]:
                p["beatport_playlist_id"] = result["beatport_playlist_id"]

        total = result['matched'] + result['unmatched']
        click.echo(f"  {result['matched']}/{total} matched, {result['added']} added")
        log_buf.write(f"  {result['matched']}/{total} matched, {result['added']} added\n")

    save_playlists(all_playlists)
    click.echo("\nSync complete!")
    log_buf.write("\nSync complete!\n")

    # Write detailed log to file (overwritten each run)
    LOG_FILE.write_text(log_buf.getvalue())
    click.echo(f"Log saved to {LOG_FILE}")


@cli.command()
@click.option("--pick", "-p", is_flag=True, default=False, help="Choose which saved playlist(s) to sync")
def sync(pick):
    """Sync all saved playlists to Beatport."""
    playlists_to_sync = load_playlists()
    if not playlists_to_sync:
        click.echo("No saved playlists. Run `spotify-beatport add` first.")
        return

    # If --pick, let the user choose which playlists to sync
    if pick:
        click.echo("\nSaved playlists:\n")
        for i, p in enumerate(playlists_to_sync, 1):
            click.echo(f"  {i}. {p['spotify_name']}")
        click.echo()
        selection = click.prompt("Enter playlist number(s) to sync (comma-separated)", type=str)
        indices = []
        for part in selection.split(","):
            part = part.strip()
            if part.isdigit():
                idx = int(part) - 1
                if 0 <= idx < len(playlists_to_sync):
                    indices.append(idx)
        if not indices:
            click.echo("No valid playlists selected.")
            return
        playlists_to_sync = [playlists_to_sync[i] for i in indices]

    _run_sync(playlists_to_sync)


# --- Unmatched ---

@cli.command()
def unmatched():
    """Show tracks that couldn't be matched on Beatport."""
    data = load_unmatched()
    if not data:
        click.echo("No unmatched tracks recorded. Run `spotify-beatport sync` first.")
        return

    total = 0
    for playlist_name, tracks in data.items():
        if not tracks:
            continue
        click.echo(f"\n{playlist_name} ({len(tracks)} unmatched):\n")
        for t in tracks:
            artists = ", ".join(t["artists"])
            click.echo(f"  - {artists} - {t['name']}")
        total += len(tracks)

    click.echo(f"\nTotal unmatched: {total}")
