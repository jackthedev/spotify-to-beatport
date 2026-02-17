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

### 1. Authenticate (one-time)

```bash
spotify-beatport auth spotify
spotify-beatport auth beatport
```

Spotify opens your browser to log in. Beatport authenticates using the username/password from your `.env` file. Tokens are saved locally and refreshed automatically.

### 2. Add playlists to sync

```bash
spotify-beatport add
```

Lists your Spotify playlists and lets you pick which ones to sync. Selections are saved so you only do this once per playlist. Newly added playlists sync automatically.

### 3. Sync

```bash
spotify-beatport sync
```

Syncs all saved playlists. Run this whenever you've added new tracks on Spotify and want them on Beatport.

```
My Playlist
  Matching  [####################################]  45/45
  43/45 matched, 43 added

Sync complete!
Log saved to sync.log
```

Each sync run saves a full log to `sync.log` in the project root (overwritten each run).

To pick specific playlists to sync:

```bash
spotify-beatport sync -p
```

### 4. Review unmatched tracks

```bash
spotify-beatport unmatched
```

Shows tracks from the last sync that couldn't be found on Beatport. These are typically non-electronic tracks or very new releases not yet on the platform.

### Other commands

```bash
spotify-beatport status    # show saved playlist mappings
spotify-beatport remove    # remove a playlist mapping
```

## Track matching

Tracks are matched by searching Beatport's catalog using the first artist name and track title from Spotify. The matching process:

1. **Parses the track name** -- splits the Spotify name into a clean title and a mix hint (e.g. "Track - Extended Mix" becomes title "Track" + hint "extended mix")
2. **Searches Beatport** by artist + cleaned track name (accents stripped for compatibility)
3. **Validates results** -- track name must be a close word-level match and at least one artist must overlap
4. **Scores by mix type** -- when a hint is present, the matching version scores highest. Without a hint, prefers Original Mix > Extended Mix > other
5. **Checks territory availability** -- skips tracks that are territory-restricted and tries the next candidate

The matcher trusts your Spotify playlist -- if you have a live version, acappella, or radio edit, it will find that version on Beatport rather than substituting a different mix.

## Roadmap

- [ ] **Single-flow command** — one command that checks auth, re-authenticates if needed, and syncs. No separate `auth` step. Nicer interactive prompts (Rich or InquirerPy).
- [ ] **Dry-run mode** (`sync --dry-run`) — preview matches without creating/modifying playlists
- [ ] **Parallel matching** — match tracks concurrently to speed up large playlists
- [ ] **Retry on transient errors** — automatic retry with backoff for Beatport 500s
- [ ] **Rich CLI output** — colored output, better progress bars, tables for status/unmatched

## Acknowledgements

Beatport authentication approach inspired by [beets-beatport4](https://github.com/Samik081/beets-beatport4), which documented the Beatport API v4 auth flow.
