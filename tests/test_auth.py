"""Tests for OAuth base class: rate limiting, adaptive throttling, RateLimitError."""

import time
from unittest.mock import MagicMock, patch

import httpx

from src.auth import OAuthClient, RateLimitError


# --- Concrete subclass for testing ---

class _StubClient(OAuthClient):
    """Minimal OAuthClient subclass for testing base class behaviour."""
    SERVICE_NAME = "test"
    TOKEN_URL = "https://example.com/token"
    API_BASE = "https://api.example.com"


def _make_client():
    """Build a _StubClient with a valid token so _get_headers() works."""
    with patch("src.auth.load_token", return_value={
        "access_token": "tok_test",
        "expires_at": time.time() + 3600,
    }):
        return _StubClient("id", "secret")


def _mock_response(status=200, json_data=None, headers=None):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status
    resp.json.return_value = json_data or {}
    resp.headers = headers or {}
    return resp


# --- RateLimitError ---

class TestRateLimitError:
    def test_with_retry_after(self):
        err = RateLimitError(retry_after=120)
        assert err.retry_after == 120
        assert err.retry_at is not None
        assert "120s" in str(err)

    def test_without_retry_after(self):
        err = RateLimitError()
        assert err.retry_after is None
        assert "few minutes" in str(err)

    def test_zero_retry_after(self):
        err = RateLimitError(retry_after=0)
        assert err.retry_after == 0
        assert "few minutes" in str(err)


# --- Adaptive throttling ---

class TestAdaptiveThrottle:
    @patch("time.sleep")
    def test_success_streak_speeds_up(self, mock_sleep):
        """After COOLDOWN_REQUESTS successes, delay should halve."""
        client = _make_client()
        # Start with an elevated delay to see it decrease
        client._request_delay = 2.0
        client._last_request_time = 0.0

        ok_resp = _mock_response(200)
        client._http = MagicMock()
        client._http.request.return_value = ok_resp

        # Fire COOLDOWN_REQUESTS requests to trigger speed-up
        for _ in range(client.COOLDOWN_REQUESTS):
            client._request_with_retry("GET", "https://api.example.com/test")

        assert client._request_delay == 1.0  # halved from 2.0

    @patch("time.sleep")
    def test_429_doubles_delay(self, mock_sleep):
        """A 429 response should double the request delay."""
        client = _make_client()
        initial_delay = client.MIN_DELAY
        client._last_request_time = 0.0

        # First call returns 429, second returns 200
        resp_429 = _mock_response(429, headers={"Retry-After": "1"})
        resp_ok = _mock_response(200)
        client._http = MagicMock()
        client._http.request.side_effect = [resp_429, resp_ok]

        client._request_with_retry("GET", "https://api.example.com/test")

        assert client._request_delay == initial_delay * 2

    @patch("time.sleep")
    def test_429_resets_success_streak(self, mock_sleep):
        """A 429 should reset the success counter."""
        client = _make_client()
        client._success_streak = 8  # almost at cooldown
        client._last_request_time = 0.0

        resp_429 = _mock_response(429, headers={"Retry-After": "1"})
        resp_ok = _mock_response(200)
        client._http = MagicMock()
        client._http.request.side_effect = [resp_429, resp_ok]

        client._request_with_retry("GET", "https://api.example.com/test")

        # Streak was reset by the 429, then incremented once by the success
        assert client._success_streak == 1

    @patch("time.sleep")
    def test_delay_never_exceeds_max(self, mock_sleep):
        """Delay should cap at MAX_DELAY even with repeated 429s."""
        client = _make_client()
        client._request_delay = client.MAX_DELAY
        client._last_request_time = 0.0

        resp_429 = _mock_response(429, headers={"Retry-After": "1"})
        resp_ok = _mock_response(200)
        client._http = MagicMock()
        client._http.request.side_effect = [resp_429, resp_ok]

        client._request_with_retry("GET", "https://api.example.com/test")

        assert client._request_delay == client.MAX_DELAY

    @patch("time.sleep")
    def test_delay_never_below_min(self, mock_sleep):
        """Delay should not drop below MIN_DELAY even after many successes."""
        client = _make_client()
        client._request_delay = client.MIN_DELAY
        client._last_request_time = 0.0

        ok_resp = _mock_response(200)
        client._http = MagicMock()
        client._http.request.return_value = ok_resp

        for _ in range(client.COOLDOWN_REQUESTS * 3):
            client._request_with_retry("GET", "https://api.example.com/test")

        assert client._request_delay == client.MIN_DELAY

    @patch("time.sleep")
    def test_on_retry_callback_called(self, mock_sleep):
        """on_retry callback should fire on each 429."""
        client = _make_client()
        client._last_request_time = 0.0
        callback = MagicMock()
        client.on_retry = callback

        resp_429 = _mock_response(429, headers={"Retry-After": "5"})
        resp_ok = _mock_response(200)
        client._http = MagicMock()
        client._http.request.side_effect = [resp_429, resp_ok]

        client._request_with_retry("GET", "https://api.example.com/test")

        callback.assert_called_once_with(5)

    @patch("time.sleep")
    def test_all_retries_exhausted_raises_rate_limit_error(self, mock_sleep):
        """When MAX_RETRIES 429s in a row, should raise RateLimitError."""
        client = _make_client()
        client._last_request_time = 0.0

        resp_429 = _mock_response(429, headers={"Retry-After": "60"})
        client._http = MagicMock()
        client._http.request.return_value = resp_429

        try:
            client._request_with_retry("GET", "https://api.example.com/test")
            assert False, "Should have raised RateLimitError"
        except RateLimitError as e:
            assert e.retry_after == 60

    @patch("time.sleep")
    def test_all_retries_exhausted_no_retry_after_header(self, mock_sleep):
        """RateLimitError with no Retry-After header gives None."""
        client = _make_client()
        client._last_request_time = 0.0

        resp_429 = _mock_response(429, headers={})
        client._http = MagicMock()
        client._http.request.return_value = resp_429

        try:
            client._request_with_retry("GET", "https://api.example.com/test")
            assert False, "Should have raised RateLimitError"
        except RateLimitError as e:
            assert e.retry_after is None
