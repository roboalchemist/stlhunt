"""Unit tests for stlhunt.http_client."""

from __future__ import annotations

import json

import httpx
import pytest

from stlhunt.http_client import HTTPClient

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


# ---------------------------------------------------------------------------
# GET tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_success(httpx_mock, tmp_path):
    """GET returns parsed JSON on 200."""
    httpx_mock.add_response(
        url="https://api.example.com/models",
        method="GET",
        status_code=200,
        content=_json_bytes({"results": [{"id": "1"}]}),
        headers={"Content-Type": "application/json"},
    )

    async with HTTPClient() as client:
        data = await client.get("https://api.example.com/models")

    assert data == {"results": [{"id": "1"}]}


@pytest.mark.asyncio
async def test_get_with_params(httpx_mock):
    """GET passes query params correctly."""
    httpx_mock.add_response(
        url="https://api.example.com/search?q=robot&limit=5",
        method="GET",
        status_code=200,
        content=_json_bytes({"hits": []}),
        headers={"Content-Type": "application/json"},
    )

    async with HTTPClient() as client:
        data = await client.get(
            "https://api.example.com/search", params={"q": "robot", "limit": "5"}
        )

    assert data == {"hits": []}


@pytest.mark.asyncio
async def test_get_user_agent(httpx_mock):
    """GET sends User-Agent: stlhunt/0.1.0."""
    httpx_mock.add_response(
        url="https://api.example.com/info",
        method="GET",
        status_code=200,
        content=_json_bytes({}),
        headers={"Content-Type": "application/json"},
        match_headers={"User-Agent": "stlhunt/0.1.0"},
    )

    async with HTTPClient() as client:
        await client.get("https://api.example.com/info")


# ---------------------------------------------------------------------------
# Retry on 500 test
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_retry_on_500(httpx_mock):
    """GET retries up to 3 times on 500, then raises."""
    for _ in range(3):
        httpx_mock.add_response(
            url="https://api.example.com/flaky",
            method="GET",
            status_code=500,
            content=b"Internal Server Error",
        )

    async with HTTPClient() as client:
        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await client.get("https://api.example.com/flaky")

    assert exc_info.value.response.status_code == 500


@pytest.mark.asyncio
async def test_retry_succeeds_on_second_attempt(httpx_mock):
    """GET succeeds after one 500 response."""
    # First call: 500
    httpx_mock.add_response(
        url="https://api.example.com/flaky",
        method="GET",
        status_code=500,
        content=b"error",
    )
    # Second call: 200
    httpx_mock.add_response(
        url="https://api.example.com/flaky",
        method="GET",
        status_code=200,
        content=_json_bytes({"ok": True}),
        headers={"Content-Type": "application/json"},
    )

    async with HTTPClient() as client:
        data = await client.get("https://api.example.com/flaky")

    assert data == {"ok": True}


# ---------------------------------------------------------------------------
# download_file tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_download_file_creates_file(httpx_mock, tmp_path):
    """download_file writes content to the destination file."""
    file_content = b"solid model\nendsolid\n"
    httpx_mock.add_response(
        url="https://files.example.com/model.stl",
        method="GET",
        status_code=200,
        content=file_content,
    )

    dest = tmp_path / "model.stl"
    async with HTTPClient() as client:
        result = await client.download_file("https://files.example.com/model.stl", dest)

    assert result == dest
    assert dest.exists()
    assert dest.read_bytes() == file_content


@pytest.mark.asyncio
async def test_download_file_creates_parent_dirs(httpx_mock, tmp_path):
    """download_file creates parent directories as needed."""
    httpx_mock.add_response(
        url="https://files.example.com/model.stl",
        method="GET",
        status_code=200,
        content=b"data",
    )

    dest = tmp_path / "nested" / "deep" / "model.stl"
    async with HTTPClient() as client:
        result = await client.download_file("https://files.example.com/model.stl", dest)

    assert result.exists()
    assert result.read_bytes() == b"data"


@pytest.mark.asyncio
async def test_download_file_progress_callback(httpx_mock, tmp_path):
    """download_file calls the progress callback with chunk sizes."""
    file_content = b"x" * 100
    httpx_mock.add_response(
        url="https://files.example.com/big.stl",
        method="GET",
        status_code=200,
        content=file_content,
    )

    received: list[int] = []

    async with HTTPClient() as client:
        await client.download_file(
            "https://files.example.com/big.stl",
            tmp_path / "big.stl",
            progress=received.append,
        )

    assert sum(received) == len(file_content)
    assert all(n > 0 for n in received)


# ---------------------------------------------------------------------------
# Context manager test
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_context_manager_closes_client(httpx_mock):
    """HTTPClient cleans up cleanly as an async context manager."""
    httpx_mock.add_response(
        url="https://api.example.com/ping",
        method="GET",
        status_code=200,
        content=_json_bytes({"pong": True}),
        headers={"Content-Type": "application/json"},
    )

    async with HTTPClient() as client:
        data = await client.get("https://api.example.com/ping")
    assert data == {"pong": True}


# ---------------------------------------------------------------------------
# 429 / Retry-After handling
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_429_large_retry_after_fails_fast_without_sleeping(httpx_mock, monkeypatch):
    """A huge Retry-After must fail immediately with one request and no sleep."""
    from stlhunt.http_client import RetryAfterTooLongError

    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("stlhunt.http_client.asyncio.sleep", _record_sleep)
    httpx_mock.add_response(
        url="https://api.example.com/huge-retry",
        method="GET",
        status_code=429,
        content=b"Rate limited",
        headers={"Retry-After": "15491"},
    )

    async with HTTPClient() as client:
        with pytest.raises(RetryAfterTooLongError) as exc_info:
            await client.get("https://api.example.com/huge-retry")

    assert exc_info.value.response.status_code == 429
    assert "15491" in str(exc_info.value)
    assert sleeps == []
    # Fail fast: no retries after an over-long Retry-After.
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_429_max_retry_after_constructor_bound(httpx_mock, monkeypatch):
    """The constructor bound controls when Retry-After fails fast."""
    from stlhunt.http_client import RetryAfterTooLongError

    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("stlhunt.http_client.asyncio.sleep", _record_sleep)
    httpx_mock.add_response(
        url="https://api.example.com/bounded",
        method="GET",
        status_code=429,
        content=b"Rate limited",
        headers={"Retry-After": "2"},
    )

    async with HTTPClient(max_retry_after=0.5) as client:
        with pytest.raises(RetryAfterTooLongError):
            await client.get("https://api.example.com/bounded")

    assert sleeps == []
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_429_max_retry_after_env_bound(httpx_mock, monkeypatch):
    """STLHUNT_MAX_RETRY_AFTER configures the fail-fast threshold."""
    from stlhunt.http_client import RetryAfterTooLongError

    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("stlhunt.http_client.asyncio.sleep", _record_sleep)
    monkeypatch.setenv("STLHUNT_MAX_RETRY_AFTER", "1")
    httpx_mock.add_response(
        url="https://api.example.com/env-bounded",
        method="GET",
        status_code=429,
        content=b"Rate limited",
        headers={"Retry-After": "60"},
    )

    async with HTTPClient() as client:
        with pytest.raises(RetryAfterTooLongError):
            await client.get("https://api.example.com/env-bounded")

    assert sleeps == []
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_429_within_bound_sleeps_and_retries(httpx_mock, monkeypatch):
    """A small Retry-After is honoured and the request is retried."""
    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("stlhunt.http_client.asyncio.sleep", _record_sleep)
    httpx_mock.add_response(
        url="https://api.example.com/small-retry",
        method="GET",
        status_code=429,
        content=b"Rate limited",
        headers={"Retry-After": "2"},
    )
    httpx_mock.add_response(
        url="https://api.example.com/small-retry",
        method="GET",
        status_code=200,
        content=_json_bytes({"ok": True}),
        headers={"Content-Type": "application/json"},
    )

    async with HTTPClient() as client:
        data = await client.get("https://api.example.com/small-retry")

    assert data == {"ok": True}
    assert 2.0 in sleeps
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_429_without_retry_after_retries_with_backoff(httpx_mock, monkeypatch):
    """429 without Retry-After still retries with exponential backoff."""
    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("stlhunt.http_client.asyncio.sleep", _record_sleep)
    httpx_mock.add_response(
        url="https://api.example.com/no-header",
        method="GET",
        status_code=429,
        content=b"Rate limited",
    )
    httpx_mock.add_response(
        url="https://api.example.com/no-header",
        method="GET",
        status_code=200,
        content=_json_bytes({"ok": True}),
        headers={"Content-Type": "application/json"},
    )

    async with HTTPClient() as client:
        data = await client.get("https://api.example.com/no-header")

    assert data == {"ok": True}
    assert len(httpx_mock.get_requests()) == 2
    assert sleeps  # tenacity backoff slept
