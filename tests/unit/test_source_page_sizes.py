"""Tests for per-source natural page-size defaults."""

from __future__ import annotations

import json
import re

import pytest

from stlhunt.models import SourceName
from stlhunt.sources import SOURCES
from stlhunt.sources.cgtrader import CGTraderSource
from stlhunt.sources.cults3d import Cults3DSource
from stlhunt.sources.fab import FabSource
from stlhunt.sources.gazebo import BASE_URL as GAZEBO_BASE_URL
from stlhunt.sources.gazebo import GazeboFuelSource
from stlhunt.sources.grabcad import GrabCADSource
from stlhunt.sources.makerworld import MakerworldSource
from stlhunt.sources.myminifactory import MyMiniFactorySource
from stlhunt.sources.printables import GRAPHQL_URL, PrintablesSource
from stlhunt.sources.smithsonian import SmithsonianSource
from stlhunt.sources.thangs import ThangsSource
from stlhunt.sources.thingiverse import ThingiverseSource

EXPECTED_PAGE_SIZES: dict[str, int] = {
    "printables": 36,
    "makerworld": 20,
    "grabcad": 100,
    "thingiverse": 20,
    "mmf": 100,
    "cults3d": 48,
    "thangs": 50,
    "fab": 24,
    "crealitycloud": 20,
    "youmagine": 20,
    "makeronline": 20,
    "pinshape": 12,
    "cgtrader": 120,
    "threeding": 24,
    "turbosquid": 50,
    "3dwarehouse": 64,
    "tinkercad": 60,
    "cncking": 9,
    "smithsonian": 24,
    "nih3d": 50,
    "nasa3d": 100,
    "traceparts": 40,
    "gazebo": 20,
    "kicad": 100,
    "freecad": 100,
    "sparkfun": 100,
    "prusa": 100,
    "mujoco": 100,
    "voron": 100,
}


def test_every_source_has_expected_default_page_size() -> None:
    actual = {sn.value: cls().default_page_size for sn, cls in SOURCES.items()}
    assert actual == EXPECTED_PAGE_SIZES
    assert set(EXPECTED_PAGE_SIZES) == {sn.value for sn in SourceName}


def test_yeggi_source_is_not_valid() -> None:
    with pytest.raises(ValueError):
        SourceName("yeggi")
    assert "yeggi" not in {sn.value for sn in SourceName}


def test_resolve_limit_and_request_page_size() -> None:
    gazebo = GazeboFuelSource()
    assert gazebo.resolve_limit(None) == 20
    assert gazebo.resolve_limit(5) == 5
    assert gazebo.request_page_size(None) == 20
    assert gazebo.request_page_size(250) == 100  # capped at server max

    # Smithsonian natural page is 24 but explicit larger API rows up to 1000 work.
    smi = SOURCES[SourceName.SMITHSONIAN]()
    assert smi.request_page_size(None) == 24
    assert smi.request_page_size(100) == 100
    assert smi.request_page_size(5000) == 1000


@pytest.mark.asyncio
async def test_gazebo_uses_natural_page_size_when_limit_omitted(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{GAZEBO_BASE_URL}?q=cube&per_page=20",
        method="GET",
        status_code=200,
        content=json.dumps([]).encode(),
        headers={"Content-Type": "application/json"},
    )
    results = await GazeboFuelSource().search("cube")
    assert results == []
    assert "per_page=20" in str(httpx_mock.get_requests()[0].url)


@pytest.mark.asyncio
async def test_printables_uses_natural_page_size_when_limit_omitted(httpx_mock) -> None:
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=json.dumps({"data": {"searchPrints2": {"items": []}}}).encode(),
        headers={"Content-Type": "application/json"},
    )
    results = await PrintablesSource().search("nema17")
    assert results == []
    payload = json.loads(httpx_mock.get_requests()[0].content)
    assert payload["variables"]["limit"] == 36


@pytest.mark.asyncio
async def test_makerworld_default_request_page_size(httpx_mock) -> None:
    httpx_mock.add_response(json={"hits": []})
    await MakerworldSource().search("gearbox")
    params = httpx_mock.get_requests()[0].url.params
    assert params["limit"] == "20"


@pytest.mark.asyncio
async def test_thingiverse_default_request_page_size(httpx_mock, monkeypatch) -> None:
    monkeypatch.setattr(
        "stlhunt.config._config_instance",
        type("C", (), {"thingiverse_token": "tok"})(),
    )
    httpx_mock.add_response(json=[])
    await ThingiverseSource().search("robot")
    assert "per_page=20" in str(httpx_mock.get_requests()[0].url)


@pytest.mark.asyncio
async def test_mmf_default_request_page_size(httpx_mock) -> None:
    source = MyMiniFactorySource()
    source.api_key = "key"
    httpx_mock.add_response(json={"items": []})
    await source.search("robot")
    assert "per_page=100" in str(httpx_mock.get_requests()[0].url)


@pytest.mark.asyncio
async def test_cults3d_default_request_page_size(httpx_mock) -> None:
    source = Cults3DSource()
    source.api_key = "key"
    source.username = "user"
    httpx_mock.add_response(json={"data": {"creationsSearchBatch": {"results": []}}})
    await source.search("robot")
    payload = json.loads(httpx_mock.get_requests()[0].content)
    assert payload["variables"]["limit"] == 48


@pytest.mark.asyncio
async def test_thangs_default_request_page_size(httpx_mock) -> None:
    httpx_mock.add_response(json={"results": []})
    await ThangsSource().search("robot")
    assert httpx_mock.get_requests()[0].url.params["pageSize"] == "50"


def test_fab_default_page_size() -> None:
    source = FabSource()
    assert source.default_page_size == 24
    assert source.max_page_size == 24
    assert source.request_page_size(None) == 24
    assert source.request_page_size(100) == 24


@pytest.mark.asyncio
async def test_cgtrader_default_request_page_size(httpx_mock) -> None:
    source = CGTraderSource()
    source.api_token = "tok"
    httpx_mock.add_response(json={"models": []})
    await source.search("vase")
    assert httpx_mock.get_requests()[0].url.params["per_page"] == "120"


@pytest.mark.asyncio
async def test_smithsonian_default_request_page_size(httpx_mock) -> None:
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/search.*"),
        json={"response": {"rows": []}},
    )
    await SmithsonianSource().search("apollo")
    assert httpx_mock.get_requests()[0].url.params["rows"] == "24"


@pytest.mark.asyncio
async def test_grabcad_default_request_page_size(httpx_mock) -> None:
    httpx_mock.add_response(json={"models": [], "total_entries": 0})
    await GrabCADSource().search("gear")
    assert httpx_mock.get_requests()[0].url.params["per_page"] == "100"
