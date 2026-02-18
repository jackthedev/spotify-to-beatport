"""Shared OAuth2 base class and callback server for API clients."""

import time
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

import httpx

from .config import load_token, save_token


class RateLimitError(Exception):
    """Raised when all retries are exhausted on a 429 rate limit."""

    def __init__(self, retry_after: int | None = None):
        self.retry_after = retry_after
        if retry_after:
            self.retry_at = datetime.now() + timedelta(seconds=retry_after)
            super().__init__(f"Rate limited. Try again at {self.retry_at.strftime('%H:%M:%S')} ({retry_after}s)")
        else:
            super().__init__("Rate limited. Try again in a few minutes.")


def run_oauth_callback(port: int, state: str) -> str | None:
    """Start a local HTTP server, wait for the OAuth redirect, return the auth code.

    After the user authenticates in their browser, the OAuth provider redirects
    back to localhost with an authorization code in the query string.
    """
    auth_code = None

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal auth_code
            qs = parse_qs(urlparse(self.path).query)

            # Verify the state param matches to prevent CSRF attacks
            if qs.get("state", [None])[0] != state:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"State mismatch")
                return

            # Extract the authorization code from the callback
            auth_code = qs.get("code", [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h2>Authenticated! You can close this tab.</h2>")

        def log_message(self, *args):
            """Suppress default HTTP server logging."""
            pass

    # Handle exactly one request (the OAuth callback), then shut down
    server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    server.handle_request()
    server.server_close()
    return auth_code


def ensure_authenticated(client: "OAuthClient") -> bool:
    """Check if a client can make authenticated requests without user interaction.

    Returns True if the token is valid or was successfully refreshed.
    Returns False if re-authentication is needed (no token or refresh failed).
    """
    if client._is_token_valid:
        return True
    if client._token and client._token.get("refresh_token"):
        try:
            client._refresh_access_token()
            return True
        except Exception:
            return False
    return False


class OAuthClient:
    """Base class for OAuth2 API clients.

    Handles token persistence, automatic refresh, and authenticated HTTP requests.
    Subclasses implement service-specific auth flows (Spotify PKCE, Beatport login).
    """

    # Subclasses must set these
    SERVICE_NAME: str = ""
    TOKEN_URL: str = ""
    API_BASE: str = ""

    # Adaptive throttling: starts at MIN_DELAY, doubles on 429, halves after
    # COOLDOWN_REQUESTS consecutive successes (back down to MIN_DELAY).
    MIN_DELAY: float = 0.3
    MAX_DELAY: float = 10.0
    COOLDOWN_REQUESTS: int = 10  # Successes needed before speeding back up

    def __init__(self, client_id: str, client_secret: str):
        if not self.SERVICE_NAME or not self.TOKEN_URL or not self.API_BASE:
            raise NotImplementedError(
                f"{type(self).__name__} must define SERVICE_NAME, TOKEN_URL, and API_BASE"
            )
        self.client_id = client_id
        self.client_secret = client_secret
        self.on_retry = None  # Optional callback(wait_seconds) for rate limit visibility
        self._last_request_time = 0.0  # Monotonic timestamp of last API request
        self._request_delay = self.MIN_DELAY  # Current adaptive delay between requests
        self._success_streak = 0  # Consecutive non-429 responses
        # Load any previously saved token from disk
        self._token = load_token(self.SERVICE_NAME)
        self._http = httpx.Client(timeout=30)

    @property
    def is_authenticated(self) -> bool:
        return self._token is not None

    @property
    def _is_token_valid(self) -> bool:
        """Check if the current access token is still within its expiry window."""
        if not self._token:
            return False
        return time.time() < self._token.get("expires_at", 0)

    def _refresh_access_token(self):
        """Use the refresh token to obtain a new access token."""
        refresh_token = self._token.get("refresh_token")
        if not refresh_token:
            raise SystemExit(f"No refresh token. Run: spotify-beatport auth {self.SERVICE_NAME}")

        # Build the request — subclasses can customise payload/headers
        data, headers = self._build_refresh_request(refresh_token)
        resp = self._http.post(self.TOKEN_URL, data=data, headers=headers)
        resp.raise_for_status()
        data = resp.json()

        # Expire 60s early to avoid edge-case token expiry mid-request
        data["expires_at"] = time.time() + data.get("expires_in", 3600) - 60

        # Some OAuth servers don't return a new refresh token — keep the old one
        if "refresh_token" not in data:
            data["refresh_token"] = refresh_token

        self._token = data
        save_token(self.SERVICE_NAME, data)

    def _build_refresh_request(self, refresh_token: str) -> tuple[dict, dict]:
        """Build the refresh token request payload and headers.

        Returns (form_data, extra_headers). Subclasses override for
        service-specific requirements (e.g. Beatport needs a Bearer header).
        """
        return {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }, {}

    def _get_headers(self) -> dict:
        """Return auth headers, refreshing the token if expired."""
        if not self._is_token_valid:
            if self._token and self._token.get("refresh_token"):
                self._refresh_access_token()
            else:
                raise SystemExit(f"Not authenticated. Run: spotify-beatport auth {self.SERVICE_NAME}")
        return {"Authorization": f"Bearer {self._token['access_token']}"}

    # --- Authenticated HTTP helpers ---

    MAX_RETRIES = 5

    def _request_with_retry(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Execute an HTTP request with adaptive throttling and retry on 429s.

        Maintains a dynamic delay between requests that adapts to the API's
        rate limit behaviour: doubles on 429, gradually halves back down
        after a streak of successful requests.
        """
        for attempt in range(self.MAX_RETRIES):
            # Adaptive throttle: space requests by the current dynamic delay
            elapsed = time.monotonic() - self._last_request_time
            if elapsed < self._request_delay:
                time.sleep(self._request_delay - elapsed)
            self._last_request_time = time.monotonic()

            resp = self._http.request(method, url, **kwargs)

            if resp.status_code != 429:
                # Success — count towards cooldown to speed back up
                self._success_streak += 1
                if self._success_streak >= self.COOLDOWN_REQUESTS:
                    self._request_delay = max(self._request_delay / 2, self.MIN_DELAY)
                    self._success_streak = 0
                return resp

            # 429 hit — slow down: double the delay and reset success streak
            self._success_streak = 0
            self._request_delay = min(self._request_delay * 2, self.MAX_DELAY)

            try:
                wait = min(int(resp.headers.get("Retry-After", 2 ** attempt)), 30)
            except (ValueError, TypeError):
                wait = 2 ** attempt
            if self.on_retry:
                self.on_retry(wait)
            time.sleep(wait)

        # All retries exhausted — get the real Retry-After for the error message
        try:
            retry_after = int(resp.headers.get("Retry-After", 0)) or None
        except (ValueError, TypeError):
            retry_after = None
        raise RateLimitError(retry_after)

    def _api_get(self, path: str, params: dict = None) -> dict:
        resp = self._request_with_retry("GET", f"{self.API_BASE}{path}", headers=self._get_headers(), params=params)
        resp.raise_for_status()
        return resp.json()

    def _api_post(self, path: str, json_data: dict = None) -> dict:
        resp = self._request_with_retry(
            "POST", f"{self.API_BASE}{path}",
            headers={**self._get_headers(), "Content-Type": "application/json"},
            json=json_data,
        )
        resp.raise_for_status()
        # Some endpoints return 204 No Content (e.g. adding tracks to a playlist)
        if resp.status_code == 204:
            return {}
        return resp.json()

    def _api_delete(self, path: str, json_data: dict = None) -> dict:
        resp = self._request_with_retry(
            "DELETE", f"{self.API_BASE}{path}",
            headers={**self._get_headers(), "Content-Type": "application/json"},
            json=json_data,
        )
        resp.raise_for_status()
        if resp.status_code == 204:
            return {}
        # Some delete endpoints return a body, some don't
        try:
            return resp.json()
        except Exception:
            return {}

    def _exchange_code(self, auth_code: str, redirect_uri: str, **extra_data) -> dict:
        """Exchange an authorization code for access + refresh tokens.

        This is the final step in the OAuth2 authorization code flow.
        Extra kwargs are passed through (e.g. code_verifier for PKCE).
        """
        resp = self._http.post(
            self.TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "redirect_uri": redirect_uri,
                "client_id": self.client_id,
                **extra_data,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        # Expire 60s early, same as refresh
        data["expires_at"] = time.time() + data.get("expires_in", 3600) - 60
        self._token = data
        save_token(self.SERVICE_NAME, data)
        return data
