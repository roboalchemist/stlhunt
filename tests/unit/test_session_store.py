"""Tests for the unified cookie store and curl_cffi HTTP backend."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

import httpx
import pytest
from curl_cffi import requests as curl_requests

from stlhunt.http_client import HTTPClient
from stlhunt.session_store import CookieStore


class _FakeCurlResponse:
    def __init__(self, status_code: int = 200, payload: dict | None = None) -> None:
        self.status_code = status_code
        self.headers = {"content-type": "application/json"}
        self.content = json.dumps(payload if payload is not None else {"ok": True}).encode()
        self.text = self.content.decode()
        self.url = "https://api.example.com/test"

    def json(self) -> dict:
        return json.loads(self.content)


class _FakeAsyncSession:
    instances: ClassVar[list[_FakeAsyncSession]] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.cookies = curl_requests.Cookies()
        self.requests: list[tuple[str, str, dict]] = []
        self.closed = False
        _FakeAsyncSession.instances.append(self)

    async def request(self, method: str, url: str, **kwargs):
        self.requests.append((method, url, kwargs))
        return _FakeCurlResponse()

    async def close(self) -> None:
        self.closed = True


def test_cookie_store_roundtrip_and_domain_matching(tmp_path: Path) -> None:
    path = tmp_path / "config" / "cookies.json"
    store = CookieStore(path)
    store.add("sid", "abc", ".example.com", path="/", secure=True)
    store.add("other", "zzz", "other.test")
    store.save()

    loaded = CookieStore(path)
    assert loaded.header_for_url("https://api.example.com/models") == "sid=abc"
    assert loaded.header_for_url("https://other.test/") == "other=zzz"
    assert loaded.header_for_url("https://notexample.com/") == ""
    assert path.stat().st_mode & 0o077 == 0


def test_cookie_store_imports_headers_state_and_config(tmp_path: Path) -> None:
    state = tmp_path / "coach-session.json"
    state.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "auth.access_token",
                        "value": "tok",
                        "domain": ".printables.com",
                        "path": "/",
                        "expires": -1,
                    },
                    {
                        "name": "cf_clearance",
                        "value": "cf",
                        "domain": ".printables.com",
                        "path": "/",
                        "secure": True,
                    },
                ]
            }
        )
    )
    store = CookieStore(tmp_path / "cookies.json")
    assert store.import_storage_state(state) == 2
    store.merge_cookie_header(".makerworld.com", "mw=1; lang=en")
    assert "auth.access_token=tok" in store.header_for_url("https://api.printables.com/graphql/")
    assert "cf_clearance=cf" in store.header_for_url("https://www.printables.com/")
    assert "mw=1" in store.header_for_url("https://makerworld.com/api")

    cfg = type(
        "Cfg",
        (),
        {
            "printables_session_cookie": "auth.access_token=cfg",
            "makerworld_session_cookie": None,
            "traceparts_session_cookie": "tp=1",
            "grabcad_session_cookie": "gsess",
        },
    )()
    store.import_config(cfg)
    assert "tp=1" in store.header_for_url("https://www.traceparts.com/en/search")
    assert "gsess" in store.header_for_url("https://grabcad.com/library")
    # Existing stored cookie wins over legacy config fallback.
    assert "auth.access_token=tok" in store.header_for_url("https://api.printables.com/")


def test_cookie_store_syncs_set_cookie_headers(tmp_path: Path) -> None:
    store = CookieStore(tmp_path / "cookies.json")
    headers = httpx.Headers(
        [
            ("set-cookie", "new=1; Path=/; HttpOnly"),
            ("set-cookie", "old=gone; Path=/; Max-Age=0"),
        ]
    )
    store.add("old", "gone", "example.com")
    assert store.sync_from_set_cookie_headers("https://example.com/x", headers) == 2
    assert store.header_for_url("https://example.com/") == "new=1"


def test_default_cookie_store_uses_config_dir(tmp_path: Path) -> None:
    store = CookieStore()
    assert store.path == tmp_path / ".config" / "stlhunt" / "cookies.json"


@pytest.mark.asyncio
async def test_curl_backend_is_default_and_impersonates_browser(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("STLHUNT_HTTP_BACKEND", raising=False)
    _FakeAsyncSession.instances.clear()
    store = CookieStore(tmp_path / "cookies.json")
    store.add("sid", "shared", ".example.com")

    with patch("stlhunt.http_client.curl_requests.AsyncSession", _FakeAsyncSession):
        async with HTTPClient(
            headers={"Accept": "application/json"},
            cookie_store=store,
            timeout=12.0,
        ) as client:
            assert client._backend == "curl_cffi"
            assert client._impersonate == "chrome124"
            data = await client.get("https://api.example.com/test")
            assert data == {"ok": True}

    session = _FakeAsyncSession.instances[-1]
    assert session.kwargs["impersonate"] == "chrome124"
    assert session.kwargs["default_headers"] is False
    assert session.kwargs["headers"]["Accept"] == "application/json"
    assert "Mozilla/5.0" in session.kwargs["headers"]["User-Agent"]
    assert session.cookies.get("sid") == "shared"
    assert session.requests[0][0] == "GET"
    assert session.requests[0][2]["timeout"] == 12.0
    assert session.closed is True


@pytest.mark.asyncio
async def test_curl_backend_raises_httpx_status_error_and_syncs_cookies(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("STLHUNT_HTTP_BACKEND", raising=False)
    _FakeAsyncSession.instances.clear()
    store = CookieStore(tmp_path / "cookies.json")

    class _ErrSession(_FakeAsyncSession):
        async def request(self, method: str, url: str, **kwargs):
            self.requests.append((method, url, kwargs))
            self.cookies.set("fresh", "yes", domain=".example.com")
            return _FakeCurlResponse(status_code=404)

    with patch("stlhunt.http_client.curl_requests.AsyncSession", _ErrSession):
        async with HTTPClient(cookie_store=store) as client:
            with pytest.raises(httpx.HTTPStatusError) as exc_info:
                await client.get("https://api.example.com/missing")
    assert exc_info.value.response.status_code == 404
    assert "fresh=yes" in store.header_for_url("https://api.example.com/")


@pytest.mark.asyncio
async def test_httpx_backend_uses_shared_cookie_store(tmp_path: Path, httpx_mock) -> None:
    store = CookieStore(tmp_path / "cookies.json")
    store.add("sid", "abc", ".example.com")
    httpx_mock.add_response(
        url="https://api.example.com/test",
        json={"ok": True},
        headers=[("set-cookie", "next=2; Path=/")],
    )
    async with HTTPClient(backend="httpx", cookie_store=store) as client:
        data = await client.get("https://api.example.com/test")
    assert data == {"ok": True}
    request = httpx_mock.get_requests()[0]
    assert "sid=abc" in request.headers.get("cookie", "")
    assert "next=2" in store.header_for_url("https://api.example.com/")


def test_cookie_store_import_storage_state_replaces_stale_domain_cookies(tmp_path: Path) -> None:
    store = CookieStore(tmp_path / "cookies.json")
    store.add("aws-waf-token", "old", ".traceparts.com")
    store.add("old-extra", "stale", ".traceparts.com")
    store.add("sid", "keep", ".example.com")
    state = tmp_path / "traceparts_state.json"
    state.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "aws-waf-token",
                        "value": "fresh",
                        "domain": ".www.traceparts.com",
                        "path": "/",
                    },
                    {"name": "apollo_auth", "value": "auth", "domain": ".traceparts.com"},
                ]
            }
        )
    )
    assert store.import_storage_state(state, replace_domains=True) == 2
    header = store.header_for_url("https://www.traceparts.com/en/search")
    assert "aws-waf-token=fresh" in header
    assert "old-extra" not in header
    assert "sid=keep" in store.header_for_url("https://api.example.com/")


def test_cookie_store_concurrent_threads_preserve_all_cookies(tmp_path: Path) -> None:
    path = tmp_path / "cookies.json"
    n_threads = 8
    per_thread = 5
    barrier = threading.Barrier(n_threads)
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            store = CookieStore(path)
            barrier.wait(timeout=10)
            for i in range(per_thread):
                store.add(
                    f"t{index}-c{i}",
                    f"v{index}-{i}",
                    f"thread{index}.example.com",
                )
                store.save()
        except BaseException as exc:  # pragma: no cover - assertion below reports it
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []

    raw = json.loads(path.read_text())
    assert isinstance(raw, dict)
    loaded = CookieStore(path)
    stored = {(c.name, c.value) for c in loaded.cookies()}
    expected = {
        (f"t{index}-c{i}", f"v{index}-{i}") for index in range(n_threads) for i in range(per_thread)
    }
    assert expected <= stored
    assert path.stat().st_mode & 0o077 == 0
    assert list(tmp_path.glob("*.tmp")) == []


_CHILD_WRITER = """
import sys
from pathlib import Path
from stlhunt.session_store import CookieStore

path = Path(sys.argv[1])
worker = sys.argv[2]
count = int(sys.argv[3])
store = CookieStore(path)
for i in range(count):
    store.add(f"{worker}-{i}", f"value-{i}", f"{worker}.example.com")
    store.save()
"""


def test_cookie_store_concurrent_processes_preserve_all_cookies(tmp_path: Path) -> None:
    path = tmp_path / "config" / "cookies.json"
    workers = ["proc0", "proc1", "proc2", "proc3"]
    per_worker = 8
    env = os.environ.copy()
    src_dir = str(Path(__file__).resolve().parents[2] / "src")
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = src_dir + (os.pathsep + existing_pythonpath if existing_pythonpath else "")

    procs = [
        subprocess.Popen(
            [sys.executable, "-c", _CHILD_WRITER, str(path), worker, str(per_worker)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for worker in workers
    ]
    results = [proc.communicate(timeout=30) for proc in procs]
    for worker, proc, (stdout, stderr) in zip(workers, procs, results, strict=True):
        assert proc.returncode == 0, f"{worker} failed: {stdout}\n{stderr}"

    raw = json.loads(path.read_text())
    assert isinstance(raw, dict)
    loaded = CookieStore(path)
    stored = {(c.name, c.value) for c in loaded.cookies()}
    expected = {(f"{worker}-{i}", f"value-{i}") for worker in workers for i in range(per_worker)}
    assert expected <= stored
    assert path.stat().st_mode & 0o077 == 0
    assert list(path.parent.glob("*.tmp")) == []


def test_cookie_store_merge_does_not_resurrect_removed_cookies(tmp_path: Path) -> None:
    path = tmp_path / "cookies.json"
    seed = CookieStore(path)
    seed.add("stale", "old", ".example.com")
    seed.add("keep", "1", ".example.com")
    seed.save()

    remover = CookieStore(path)
    adder = CookieStore(path)
    remover.add("stale", "old", ".example.com", expires=time.time() - 10)
    remover.save()
    adder.add("fresh", "2", ".example.com")
    adder.save()

    loaded = CookieStore(path)
    header = loaded.header_for_url("https://example.com/")
    assert "stale=" not in header
    assert "keep=1" in header
    assert "fresh=2" in header


def test_cookie_store_save_leaves_no_temp_files(tmp_path: Path) -> None:
    store = CookieStore(tmp_path / "cookies.json")
    store.add("sid", "abc", ".example.com")
    store.save()
    names = [p.name for p in tmp_path.iterdir()]
    assert "cookies.json" in names
    assert not any(name.endswith(".tmp") for name in names)


def test_cookie_store_rotation_replaces_related_domain_cookie(tmp_path: Path) -> None:
    store = CookieStore(tmp_path / "cookies.json")
    store.add("apollo_auth", "auth", ".traceparts.com")
    store.add("aws-waf-token", "old", ".traceparts.com")
    store.save()
    headers = httpx.Headers(
        [("set-cookie", "aws-waf-token=rotated; Domain=.www.traceparts.com; Path=/; Secure")]
    )
    assert store.sync_from_set_cookie_headers("https://www.traceparts.com/en/search", headers) == 1
    header = store.header_for_url("https://www.traceparts.com/en/search")
    assert "aws-waf-token=rotated" in header
    assert "aws-waf-token=old" not in header
    assert "apollo_auth=auth" in header

    reloaded = CookieStore(tmp_path / "cookies.json")
    rotated_header = reloaded.header_for_url("https://www.traceparts.com/en/search")
    assert "aws-waf-token=rotated" in rotated_header
    assert "aws-waf-token=old" not in rotated_header


def test_cookie_store_import_config_does_not_readd_stale_related_cookie(tmp_path: Path) -> None:
    store = CookieStore(tmp_path / "cookies.json")
    store.add("aws-waf-token", "fresh", ".www.traceparts.com")
    cfg = type(
        "Cfg",
        (),
        {
            "printables_session_cookie": None,
            "makerworld_session_cookie": None,
            "traceparts_session_cookie": "aws-waf-token=stale; apollo_auth=auth",
            "grabcad_session_cookie": None,
        },
    )()
    store.import_config(cfg)
    header = store.header_for_url("https://www.traceparts.com/en/search")
    assert "aws-waf-token=fresh" in header
    assert "aws-waf-token=stale" not in header
    assert "apollo_auth=auth" in header


def test_cookie_store_replace_cookie_header(tmp_path: Path) -> None:
    store = CookieStore(tmp_path / "cookies.json")
    store.add("old", "1", ".traceparts.com")
    store.add("old-sub", "2", ".www.traceparts.com")
    store.add("sid", "keep", ".example.com")
    assert (
        store.replace_cookie_header(".traceparts.com", "apollo_auth=new; tp_hv=hv", persist=True)
        == 2
    )
    header = store.header_for_url("https://www.traceparts.com/en/search")
    assert "apollo_auth=new" in header
    assert "tp_hv=hv" in header
    assert "old=" not in header
    assert "old-sub" not in header
    assert "sid=keep" in store.header_for_url("https://api.example.com/")
    reloaded = CookieStore(tmp_path / "cookies.json")
    assert "apollo_auth=new" in reloaded.header_for_url("https://www.traceparts.com/")

    # Invalid header without name=value pairs must not wipe existing cookies.
    assert store.replace_cookie_header(".traceparts.com", "not-a-cookie", persist=True) == 0
    assert "apollo_auth=new" in store.header_for_url("https://www.traceparts.com/")
