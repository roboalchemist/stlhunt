"""Unit tests for the Gazebo Fuel source adapter."""

from __future__ import annotations

import json

import pytest

from stlhunt.models import FileFormat, SourceName
from stlhunt.sources.gazebo import BASE_URL, GazeboFuelSource


def _json_bytes(data: dict | list) -> bytes:
    return json.dumps(data).encode()


def _models_response() -> list[dict]:
    return [
        {
            "name": "cube",
            "owner": "openrobotics",
            "description": "A simple cube model",
            "likes": 12,
            "downloads": 345,
            "license_name": "CC-BY-4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "filesize": 1024,
            "url_name": "cube",
            "thumbnail_url": "/openrobotics/models/cube/tip/files/thumbnails/0.jpg",
        },
        {
            "name": "cube_room",
            "owner": "another_owner",
            "description": "A room with a cube",
            "likes": 1,
            "downloads": 2,
            "license_name": "Apache-2.0",
            "license_url": "https://www.apache.org/licenses/LICENSE-2.0",
            "filesize": 2048,
            "url_name": "cube_room",
        },
    ]


@pytest.fixture
def source() -> GazeboFuelSource:
    return GazeboFuelSource()


@pytest.mark.asyncio
async def test_is_available_true(source):
    assert await source.is_available() is True


@pytest.mark.asyncio
async def test_search_maps_fields(httpx_mock, source):
    httpx_mock.add_response(
        url=f"{BASE_URL}?q=cube&per_page=2",
        method="GET",
        status_code=200,
        content=_json_bytes(_models_response()),
        headers={"Content-Type": "application/json"},
    )

    results = await source.search("cube", limit=2)

    assert len(results) == 2
    first = results[0]
    assert first.id == "openrobotics/cube"
    assert first.source == SourceName.GAZEBO
    assert first.title == "cube"
    assert first.description == "A simple cube model"
    assert first.creator == "openrobotics"
    assert first.license == "CC-BY-4.0"
    assert first.url == "https://app.gazebosim.org/openrobotics/fuel/models/cube"
    assert first.likes == 12
    assert first.downloads == 345
    assert first.thumbnail_url == (
        "https://fuel.gazebosim.org/1.0/openrobotics/models/cube/tip/files/thumbnails/0.jpg"
    )
    assert first.source_id() == "gazebo:openrobotics/cube"


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock, source):
    httpx_mock.add_response(
        url=f"{BASE_URL}?q=cube&per_page=2",
        method="GET",
        status_code=404,
        content=b"not found",
    )

    results = await source.search("cube", limit=2)

    assert results == []


@pytest.mark.asyncio
async def test_search_limits_results(httpx_mock, source):
    httpx_mock.add_response(
        url=f"{BASE_URL}?q=cube&per_page=1",
        method="GET",
        status_code=200,
        content=_json_bytes(_models_response()),
        headers={"Content-Type": "application/json"},
    )

    results = await source.search("cube", limit=1)

    assert len(results) == 1
    assert results[0].id == "openrobotics/cube"


DETAIL_URL = "https://fuel.gazebosim.org/1.0/openrobotics/models/cube"
FILES_URL = f"{DETAIL_URL}/tip/files"


def _detail_response(**overrides) -> dict:
    data = {
        "name": "cube",
        "owner": "openrobotics",
        "description": "A simple cube model",
        "likes": 12,
        "downloads": 345,
        "license_name": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "filesize": 1024,
        "version": 1,
        "thumbnail_url": "/openrobotics/models/cube/tip/files/thumbnails/0.jpg",
        "tags": ["cube", "test"],
        "categories": ["Test Category"],
    }
    data.update(overrides)
    return data


def _files_response() -> dict:
    return {
        "name": "cube",
        "owner": "openrobotics",
        "version": 1,
        "file_tree": [
            {"name": "model.config", "path": "/model.config"},
            {"name": "model.sdf", "path": "/model.sdf"},
            {
                "name": "textures",
                "path": "/textures",
                "children": [{"name": "cube.png", "path": "/textures/cube.png"}],
            },
            {
                "name": "thumbnails",
                "path": "/thumbnails",
                "children": [{"name": "0.jpg", "path": "/thumbnails/0.jpg"}],
            },
        ],
    }


@pytest.mark.asyncio
async def test_get_finds_exact_match(httpx_mock, source):
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=_detail_response())
    httpx_mock.add_response(url=FILES_URL, method="GET", json=_files_response())

    detail = await source.get("openrobotics/cube")

    assert detail.id == "openrobotics/cube"
    assert detail.title == "cube"
    assert detail.description == "A simple cube model"
    assert detail.creator == "openrobotics"
    assert detail.license == "CC-BY-4.0"
    assert detail.likes == 12
    assert detail.downloads == 345
    assert detail.tags == ["cube", "test"]
    assert detail.categories == ["Test Category"]
    assert detail.thumbnail_url == (
        "https://fuel.gazebosim.org/1.0/openrobotics/models/cube/tip/files/thumbnails/0.jpg"
    )
    assert [f.name for f in detail.files] == [
        "model.config",
        "model.sdf",
        "cube.png",
        "0.jpg",
    ]
    assert detail.files[0].url == f"{DETAIL_URL}/tip/files/model.config"
    assert detail.files[2].url == f"{DETAIL_URL}/tip/files/textures/cube.png"
    assert detail.files[2].format == FileFormat.OTHER
    assert detail.images == [
        f"{DETAIL_URL}/tip/files/textures/cube.png",
        f"{DETAIL_URL}/tip/files/thumbnails/0.jpg",
    ]
    # Detail was fetched directly; the list endpoint was not queried.
    requests = httpx_mock.get_requests()
    assert [str(r.url) for r in requests] == [DETAIL_URL, FILES_URL]


@pytest.mark.asyncio
async def test_get_by_name_without_owner(httpx_mock, source):
    httpx_mock.add_response(
        url=f"{BASE_URL}?q=cube_room&per_page=100",
        method="GET",
        status_code=200,
        content=_json_bytes(_models_response()),
        headers={"Content-Type": "application/json"},
    )
    detail_url = "https://fuel.gazebosim.org/1.0/another_owner/models/cube_room"
    httpx_mock.add_response(
        url=detail_url,
        method="GET",
        json={"name": "cube_room", "owner": "another_owner", "tags": ["room"]},
    )
    httpx_mock.add_response(
        url=f"{detail_url}/tip/files",
        method="GET",
        json={
            "file_tree": [
                {"name": "model.sdf", "path": "/model.sdf"},
            ]
        },
    )

    detail = await source.get("cube_room")

    assert detail.id == "another_owner/cube_room"
    assert detail.title == "cube_room"
    assert detail.tags == ["room"]
    assert [f.name for f in detail.files] == ["model.sdf"]
    assert detail.files[0].url == f"{detail_url}/tip/files/model.sdf"


@pytest.mark.asyncio
async def test_get_not_found_raises_value_error(httpx_mock, source):
    httpx_mock.add_response(
        url="https://fuel.gazebosim.org/1.0/wrongowner/models/cube",
        method="GET",
        status_code=404,
        content=b"not found",
    )

    with pytest.raises(ValueError, match="not found"):
        await source.get("wrongowner/cube")


@pytest.mark.asyncio
async def test_get_http_error_raises_value_error(httpx_mock, source):
    httpx_mock.add_response(url=DETAIL_URL, method="GET", status_code=400, content=b"bad")
    with pytest.raises(ValueError, match="Failed to fetch"):
        await source.get("openrobotics/cube")


@pytest.mark.asyncio
async def test_get_malformed_response_raises_value_error(httpx_mock, source):
    httpx_mock.add_response(
        url=DETAIL_URL,
        method="GET",
        status_code=200,
        content=_json_bytes({"unexpected": True}),
        headers={"Content-Type": "application/json"},
    )

    with pytest.raises(ValueError, match="Unexpected"):
        await source.get("openrobotics/cube")


@pytest.mark.asyncio
async def test_get_with_files_and_download_url(httpx_mock, source):
    item = {
        "name": "cube",
        "owner": "openrobotics",
        "files": [
            {
                "name": "model.stl",
                "url": "https://example.com/model.stl",
                "size_bytes": 512,
            },
            {
                "name": "model.obj",
                "download_url": "https://example.com/model.obj",
            },
        ],
    }
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=item)
    httpx_mock.add_response(url=FILES_URL, method="GET", json={"file_tree": []})

    detail = await source.get("openrobotics/cube")

    assert len(detail.files) == 2
    assert detail.files[0].url == "https://example.com/model.stl"
    assert detail.files[0].format == FileFormat.STL
    assert detail.files[0].size_bytes == 512
    assert detail.files[1].format == FileFormat.OBJ


@pytest.mark.asyncio
async def test_get_download_url_field(httpx_mock, source):
    item = {
        "name": "cube",
        "owner": "openrobotics",
        "download_url": "https://example.com/cube.zip",
        "filesize": 4096,
    }
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=item)
    httpx_mock.add_response(url=FILES_URL, method="GET", json={"file_tree": []})

    detail = await source.get("openrobotics/cube")

    assert len(detail.files) == 1
    assert detail.files[0].name == "cube.zip"
    assert detail.files[0].url == "https://example.com/cube.zip"
    assert detail.files[0].size_bytes == 4096


@pytest.mark.asyncio
async def test_get_falls_back_to_zip_when_file_tree_fails(httpx_mock, source):
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=_detail_response())
    httpx_mock.add_response(url=FILES_URL, method="GET", status_code=404, content=b"no tree")

    detail = await source.get("openrobotics/cube")

    assert len(detail.files) == 1
    assert detail.files[0].name == "cube.zip"
    assert detail.files[0].url == f"{DETAIL_URL}.zip"
    assert detail.files[0].size_bytes == 1024
    assert detail.files[0].format == FileFormat.OTHER


def test_flatten_file_tree_nested_paths():
    from stlhunt.sources.gazebo import _flatten_file_tree

    nodes = [
        {
            "name": "material",
            "path": "/material",
            "children": [
                {
                    "name": "script",
                    "path": "/material/script",
                    "children": [{"name": "tv.material", "path": "/material/script/tv.material"}],
                }
            ],
        },
        {"name": "model.config", "path": "/model.config"},
        {"name": "model.sdf"},  # path derived from parent/name when missing
    ]
    assert _flatten_file_tree(nodes) == [
        "material/script/tv.material",
        "model.config",
        "model.sdf",
    ]


@pytest.mark.asyncio
async def test_search_missing_owner_uses_fallback_url_and_license_url(httpx_mock, source):
    item = {
        "name": "orphan",
        "license_url": "https://example.com/license",
        "likes": 0,
        "downloads": 0,
    }
    httpx_mock.add_response(
        url=f"{BASE_URL}?q=orphan&per_page=3",
        method="GET",
        status_code=200,
        content=_json_bytes([item]),
        headers={"Content-Type": "application/json"},
    )

    results = await source.search("orphan", limit=3)

    assert len(results) == 1
    assert results[0].id == "orphan"
    assert results[0].creator == "Gazebo Fuel"
    assert results[0].license == "https://example.com/license"
    assert results[0].url == "https://fuel.gazebosim.org/1.0/models?q=orphan"


def test_cli_download_gazebo_files(httpx_mock, tmp_path):
    from typer.testing import CliRunner

    from stlhunt.main import app

    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=_detail_response())
    httpx_mock.add_response(
        url=FILES_URL,
        method="GET",
        json={
            "file_tree": [
                {"name": "model.config", "path": "/model.config"},
                {"name": "model.sdf", "path": "/model.sdf"},
            ]
        },
    )
    httpx_mock.add_response(
        url=f"{DETAIL_URL}/tip/files/model.config", method="GET", content=b"<model>"
    )
    httpx_mock.add_response(
        url=f"{DETAIL_URL}/tip/files/model.sdf", method="GET", content=b"<sdf/>"
    )

    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "download",
            "gazebo:openrobotics/cube",
            "--dest",
            str(tmp_path),
            "--no-images",
            "--format",
            "json",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    names = sorted(path.rsplit("/", 1)[-1] for path in payload["downloaded"])
    assert names == ["model.config", "model.sdf"]
    dest_dir = tmp_path / "gazebo_openrobotics/cube"
    # IDs with a slash create a nested path under the destination.
    assert (dest_dir / "model.config").read_bytes() == b"<model>"
    assert (dest_dir / "model.sdf").read_bytes() == b"<sdf/>"
