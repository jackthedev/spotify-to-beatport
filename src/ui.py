"""Centralised Rich output helpers.

All Rich usage lives here. Other modules import helpers, never Rich directly.
"""

import time

from rich.console import Console
from rich.live import Live
from rich.table import Table

console = Console()


# --- Print helpers ---

def print_header(text: str):
    """Display a prominent section header."""
    console.print(f"\n[bold cyan]{text}[/bold cyan]")


def print_success(text: str):
    """Display a success message in green."""
    console.print(f"[green]{text}[/green]")


def print_warning(text: str):
    """Display a warning message in yellow."""
    console.print(f"[yellow]{text}[/yellow]")



def print_info(text: str):
    """Display an informational message."""
    console.print(text)


def print_step(text: str):
    """Display an indented step detail."""
    console.print(f"  [dim]>[/dim] {text}")


# --- Table builders ---

def playlist_table(playlists: list[dict], numbered: bool = True) -> Table:
    """Build a table of Spotify playlists with name and track count."""
    table = Table(show_header=True, header_style="bold")
    if numbered:
        table.add_column("#", style="dim", width=4, justify="right")
    table.add_column("Playlist")
    table.add_column("Tracks", justify="right", style="cyan")

    for i, p in enumerate(playlists, 1):
        count = str(p.get("track_count", 0))
        if numbered:
            table.add_row(str(i), p["name"], count)
        else:
            table.add_row(p["name"], count)
    return table


def status_table(playlists: list[dict]) -> Table:
    """Build a table of saved playlist mappings with sync status."""
    table = Table(show_header=True, header_style="bold")
    table.add_column("Spotify Playlist")
    table.add_column("Beatport Playlist")
    table.add_column("Status", justify="center")

    for p in playlists:
        bp_id = p.get("beatport_playlist_id")
        status = f"[green]synced (ID: {bp_id})[/green]" if bp_id else "[dim]not yet synced[/dim]"
        table.add_row(p["spotify_name"], p["beatport_playlist_name"], status)
    return table


def unmatched_table(playlist_name: str, tracks: list[dict]) -> Table:
    """Build a table of unmatched tracks for a single playlist."""
    table = Table(title=f"[yellow]{playlist_name} ({len(tracks)} unmatched)[/yellow]",
                  show_header=True, header_style="bold")
    table.add_column("Artist")
    table.add_column("Track")

    for t in tracks:
        artists = ", ".join(t["artists"])
        table.add_row(artists, t["name"])
    return table


def sync_results_table(results: list[dict]) -> Table:
    """Build a summary table of sync results across playlists."""
    table = Table(show_header=True, header_style="bold")
    table.add_column("Playlist")
    table.add_column("Matched", justify="right")
    table.add_column("Added", justify="right", style="green")
    table.add_column("Unmatched", justify="right", style="yellow")

    for r in results:
        total = r["matched"] + r["unmatched"]
        table.add_row(
            r["name"],
            f"{r['matched']}/{total}",
            str(r["added"]),
            str(r["unmatched"]),
        )
    return table


# --- Live sync display ---

def _format_elapsed(seconds: float) -> str:
    """Format seconds as M:SS."""
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


class SyncDisplay:
    """Live-updating table that shows sync progress across playlists."""

    def __init__(self, playlist_names: list[str]):
        self._names = playlist_names
        self._states = {}
        for name in playlist_names:
            self._states[name] = {
                "current": 0, "total": 0,
                "status": "waiting", "elapsed": 0.0,
                "message": "",
            }
        self._start_times = {}
        self._live = Live(self._build_table(), console=console, refresh_per_second=8)

    def _build_table(self) -> Table:
        table = Table(show_header=True, header_style="bold")
        table.add_column("Playlist")
        table.add_column("Progress", justify="right", width=12)
        table.add_column("Time", justify="right", width=8)
        table.add_column("Status", justify="center")
        table.add_column("Note", style="yellow")

        for name in self._names:
            s = self._states[name]
            note = s["message"]
            if s["status"] == "waiting":
                progress = "[dim]—[/dim]"
                elapsed = "[dim]—[/dim]"
                status = "[dim]WAITING[/dim]"
            elif s["status"] == "syncing":
                progress = f"{s['current']}/{s['total']}"
                elapsed = _format_elapsed(s["elapsed"])
                status = "[cyan]SYNCING[/cyan]"
            else:  # done
                progress = f"{s['current']}/{s['total']}"
                elapsed = _format_elapsed(s["elapsed"])
                status = "[green]DONE[/green]"

            table.add_row(name, progress, elapsed, status, note)
        return table

    def start(self):
        self._live.start()

    def stop(self):
        self._live.stop()

    def begin_playlist(self, name: str):
        """Mark a playlist as actively syncing."""
        self._start_times[name] = time.monotonic()
        self._states[name]["status"] = "syncing"
        self._live.update(self._build_table())

    def set_status(self, name: str, message: str):
        """Set a temporary status message (e.g. rate limit warning)."""
        self._states[name]["message"] = message
        self._states[name]["elapsed"] = time.monotonic() - self._start_times[name]
        self._live.update(self._build_table())

    def update_progress(self, name: str, current: int, total: int):
        """Update the progress for a playlist."""
        self._states[name]["current"] = current
        self._states[name]["total"] = total
        self._states[name]["message"] = ""
        self._states[name]["elapsed"] = time.monotonic() - self._start_times[name]
        self._live.update(self._build_table())

    def finish_playlist(self, name: str):
        """Mark a playlist as complete."""
        self._states[name]["status"] = "done"
        self._states[name]["message"] = "Synced to Beatport"
        self._states[name]["elapsed"] = time.monotonic() - self._start_times[name]
        self._live.update(self._build_table())
