# Spotify to Beatport Sync

CLI tool that syncs your Spotify playlists to Beatport. Curate and discover tracks on Spotify, then sync them to Beatport playlists.

## How it works

1. Reads tracks from your Spotify playlists
2. Searches Beatport's catalog for each track by artist and title
3. Scores candidates by mix type to find the right version
4. Creates the corresponding playlist on your Beatport account
5. Logs any tracks that couldn't be found for manual review

## Important

- **Each sync deletes and recreates the Beatport playlist from scratch.** This guarantees no duplicates or stale tracks, but it means any manual edits you make to the Beatport playlist will be lost on the next sync.
- Beatport playlists are prefixed with `[Spotify Sync]` so they're easy to identify and won't collide with your other playlists.

## Setup

### Prerequisites

- Python 3.10+
- A [Spotify Developer](https://developer.spotify.com/dashboard) app (free)
- A Beatport account (username + password)

### Install

```bash
git clone <repo-url>
cd spotify-to-beatport
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Configure

Copy the example env file and fill in your API credentials:

```bash
cp .env.example .env
```

```
SPOTIFY_CLIENT_ID=your_spotify_client_id
SPOTIFY_CLIENT_SECRET=your_spotify_client_secret
BEATPORT_CLIENT_ID=your_beatport_client_id
BEATPORT_USERNAME=your_beatport_username
BEATPORT_PASSWORD=your_beatport_password
```

For Spotify, create an app in the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard), set the redirect URI to `http://127.0.0.1:8888/callback`, and add your Spotify account under **Settings > User Management** (required while the app is in Development Mode).

For Beatport, the `client_id` comes from Beatport's API docs page. Visit `https://api.beatport.com/v4/docs/`, inspect the page's JavaScript sources, and look for `API_CLIENT_ID`. Username and password are your normal Beatport login credentials.

## Usage

### Quick start

```bash
spotify-beatport run
```

This single command handles everything: authenticates both services, shows your saved playlists, and lets you sync or add more. After adding new playlists you can choose to sync just the new ones or all of them. A live table shows progress across all playlists.

To pick specific playlists to sync:

```bash
spotify-beatport run -p
```

Each sync run saves a full log to `sync.log` in the project root (overwritten each run).

### Review unmatched tracks

```bash
spotify-beatport unmatched
```

Shows tracks from the last sync that couldn't be found on Beatport. These are typically non-electronic tracks or very new releases not yet on the platform.

### Other commands

```bash
spotify-beatport status    # show saved playlist mappings
spotify-beatport remove    # remove a playlist mapping
spotify-beatport auth spotify   # re-authenticate Spotify
spotify-beatport auth beatport  # re-authenticate Beatport
```

## Track matching

Tracks are matched by searching Beatport's catalog using the first artist name and track title from Spotify. The matching process:

1. **Parses the track name** -- splits the Spotify name into a clean title and a mix hint (e.g. "Track - Extended Mix" becomes title "Track" + hint "extended mix")
2. **Searches Beatport** by artist + cleaned track name (accents stripped for compatibility)
3. **Validates results** -- track name must be a close word-level match and at least one artist must overlap
4. **Scores by mix type** -- when a hint is present, the matching version scores highest. Without a hint, prefers Original Mix > Extended Mix > other
5. **Checks territory availability** -- skips tracks that are territory-restricted and tries the next candidate

The matcher trusts your Spotify playlist -- if you have a live version, acappella, or radio edit, it will find that version on Beatport rather than substituting a different mix.

## Known issues

- **Spotify rate limits** — Development Mode apps have aggressive rate limits. The tool uses adaptive throttling (starts fast, slows down on 429s, speeds back up after sustained success) and retries automatically. If all retries are exhausted, you'll see a clear message with the time to try again. Progress is saved between runs.
- **No parallel matching** — sequential only, since parallel requests would hit rate limits faster.

## TODO

- **Playlist caching via `snapshot_id`** — cache Spotify tracks locally after first fetch. On subsequent runs, compare `snapshot_id` from `GET /me/playlists` to detect changes. Only call `GET /playlists/{id}/items` for playlists that have actually changed. Dramatically reduces Spotify API calls.
- **Offline/cache-only mode** — `--offline` or `--cached` flag to skip Spotify entirely and sync from local cache. Useful when rate limited.
- **Dry-run mode** — preview matches without creating/modifying Beatport playlists.

## Acknowledgements

Beatport authentication approach inspired by [beets-beatport4](https://github.com/Samik081/beets-beatport4), which documented the Beatport API v4 auth flow.
