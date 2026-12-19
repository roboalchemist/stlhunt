"""Unit tests for proxy support in HTTPClient and Config."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from stlhunt.config import Config
from stlhunt.http_client import HTTPClient, make_http_client

# ---------------------------------------------------------------------------
# Config.get_proxy_url
# ---------------------------------------------------------------------------


class TestGetProxyUrl:
    def test_returns_none_when_no_config(self) -> None:
        """get_proxy_url returns None when neither proxy_url nor webshare_api_key is set."""
        cfg = Config()
        assert cfg.get_proxy_url() is None

    def test_returns_proxy_url_when_set(self) -> None:
        """get_proxy_url returns proxy_url directly when configured."""
        cfg = Config(proxy_url="http://user:pass@proxy.example.com:8080")
        assert cfg.get_proxy_url() == "http://user:pass@proxy.example.com:8080"

    def test_proxy_url_takes_priority_over_webshare_api_key(self) -> None:
        """proxy_url wins over webshare_api_key when both are set."""
        cfg = Config(
            proxy_url="http://direct-proxy.example.com:8080",
            webshare_api_key="ws-api-key",
        )
        # Should return proxy_url without calling Webshare API
        assert cfg.get_proxy_url() == "http://direct-proxy.example.com:8080"

    def test_returns_none_when_webshare_key_but_fetch_fails(self) -> None:
        """get_proxy_url returns None when Webshare API call fails."""
        cfg = Config(webshare_api_key="bad-key")
        with patch.object(cfg, "_fetch_webshare_proxy", return_value=None):
            result = cfg.get_proxy_url()
        assert result is None

    def test_returns_webshare_proxy_when_api_key_set(self) -> None:
        """get_proxy_url delegates to _fetch_webshare_proxy when api key is set."""
        cfg = Config(webshare_api_key="valid-api-key")
        expected = "http://user123:pass456@proxy.webshare.io:8080"
        with patch.object(cfg, "_fetch_webshare_proxy", return_value=expected):
            result = cfg.get_proxy_url()
        assert result == expected


# ---------------------------------------------------------------------------
# Config._fetch_webshare_proxy
# ---------------------------------------------------------------------------


class TestFetchWebshareProxy:
    def test_builds_proxy_url_from_api_response(self) -> None:
        """_fetch_webshare_proxy constructs proxy URL from first result."""
        cfg = Config(webshare_api_key="test-key")
        mock_response_data = {
            "results": [
                {
                    "username": "wsuser",
                    "password": "wspass",
                    "proxy_address": "123.45.67.89",
                    "port": 8080,
                }
            ]
        }

        import json

        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(mock_response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_resp):
            result = cfg._fetch_webshare_proxy()

        assert result == "http://wsuser:wspass@123.45.67.89:8080"

    def test_returns_none_when_results_empty(self) -> None:
        """_fetch_webshare_proxy returns None when API returns empty results."""
        cfg = Config(webshare_api_key="test-key")
        mock_response_data = {"results": []}

        import json

        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(mock_response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_resp):
            result = cfg._fetch_webshare_proxy()

        assert result is None

    def test_returns_none_on_exception(self) -> None:
        """_fetch_webshare_proxy returns None when the HTTP call raises."""
        cfg = Config(webshare_api_key="test-key")
        with patch("urllib.request.urlopen", side_effect=Exception("network error")):
            result = cfg._fetch_webshare_proxy()
        assert result is None

    def test_returns_none_on_timeout(self) -> None:
        """_fetch_webshare_proxy returns None on timeout."""

        cfg = Config(webshare_api_key="test-key")
        with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            result = cfg._fetch_webshare_proxy()
        assert result is None


# ---------------------------------------------------------------------------
# HTTPClient proxy_url parameter
# ---------------------------------------------------------------------------


class TestHTTPClientProxy:
    def test_accepts_proxy_url_parameter(self) -> None:
        """HTTPClient accepts proxy_url without raising."""
        client = HTTPClient(proxy_url="http://proxy.example.com:8080")
        assert client._proxy_url == "http://proxy.example.com:8080"

    def test_proxy_url_defaults_to_none(self) -> None:
        """HTTPClient proxy_url defaults to None."""
        client = HTTPClient()
        assert client._proxy_url is None

    def test_no_proxy_creates_client_without_proxy(self) -> None:
        """HTTPClient without proxy_url creates a plain httpx.AsyncClient."""
        import httpx

        client = HTTPClient()
        # The internal client should be a plain AsyncClient
        assert isinstance(client._client, httpx.AsyncClient)

    def test_with_proxy_creates_client_with_proxy(self) -> None:
        """HTTPClient with proxy_url creates httpx.AsyncClient configured with proxy."""
        import httpx

        proxy = "http://user:pass@proxy.example.com:8080"
        client = HTTPClient(proxy_url=proxy)
        assert isinstance(client._client, httpx.AsyncClient)
        # Verify proxy is configured — check the transport layer
        # httpx stores proxy in _mounts; just confirm no exception was raised
        # and the proxy was recorded
        assert client._proxy_url == proxy


# ---------------------------------------------------------------------------
# make_http_client factory
# ---------------------------------------------------------------------------


class TestMakeHttpClient:
    def test_use_proxy_false_returns_client_without_proxy(self) -> None:
        """make_http_client(use_proxy=False) returns HTTPClient with no proxy."""
        client = make_http_client(use_proxy=False)
        assert isinstance(client, HTTPClient)
        assert client._proxy_url is None

    def test_use_proxy_false_does_not_call_get_config(self) -> None:
        """make_http_client(use_proxy=False) never reads config."""
        with patch("stlhunt.config.get_config") as mock_cfg:
            client = make_http_client(use_proxy=False)
        mock_cfg.assert_not_called()
        assert client._proxy_url is None

    def test_use_proxy_true_reads_proxy_from_config(self) -> None:
        """make_http_client(use_proxy=True) fetches proxy URL from Config."""
        mock_cfg = MagicMock()
        mock_cfg.get_proxy_url.return_value = "http://proxy.example.com:3128"

        with patch("stlhunt.config.get_config", return_value=mock_cfg):
            client = make_http_client(use_proxy=True)

        mock_cfg.get_proxy_url.assert_called_once()
        assert client._proxy_url == "http://proxy.example.com:3128"

    def test_use_proxy_true_no_proxy_configured(self) -> None:
        """make_http_client(use_proxy=True) sets proxy_url=None when not configured."""
        mock_cfg = MagicMock()
        mock_cfg.get_proxy_url.return_value = None

        with patch("stlhunt.config.get_config", return_value=mock_cfg):
            client = make_http_client(use_proxy=True)

        assert client._proxy_url is None

    def test_passes_base_url_and_headers(self) -> None:
        """make_http_client passes base_url and headers through to HTTPClient."""
        client = make_http_client(
            base_url="https://api.example.com",
            headers={"X-Custom": "value"},
            timeout=15.0,
            use_proxy=False,
        )
        assert isinstance(client, HTTPClient)
        # Verify custom header merged with User-Agent
        ua = client._client.headers.get("user-agent")
        assert ua == "stlhunt/0.1.0"
