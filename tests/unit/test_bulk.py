"""Unit tests for stlhunt.bulk (hermetic: no live network or git)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from stlhunt import bulk
from stlhunt.bulk import (
    BULK_SOURCE_MAP,
    BULK_SOURCES,
    BulkSource,
    fetch_source,
    get_source,
    list_sources,
    plan_fetch,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _zip_bytes(files: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _page_zip_source(
    name: str = "example-page-zip",
    url: str = "https://example.com/projectresources/step-parts-library.162",
) -> BulkSource:
    return BulkSource(
        name=name,
        title="Example page ZIP source",
        category="mechanical",
        kind="page_zip",
        url=url,
        license="MIT",
        formats=".STEP (ZIP archive)",
        notes="Synthetic page_zip source for tests",
    )


EXPECTED_NAMES = {
    # mechanical
    "freecad-library",
    "bolts",
    "bd-warehouse",
    "cq-warehouse",
    "cq-gears",
    "py-gearworks",
    "cqgridfinity",
    "partcad",
    "freecad-fastenerswb",
    "fcgear",
    "bosl2",
    "openscad-mcad",
    "nopscadlib",
    "threads-scad",
    "gridfinity-rebuilt-openscad",
    "vorondesign",
    "prusa-i3",
    "open-source-ecology",
    "sparkfun-3d-models",
    # ecad
    "kicad-official",
    "cdfer-jlcpcb-kicad",
    "jlcparts",
    "cdfer-jlcpcb-parts-db",
    "manufacturer-kicad-repos",
    "adafruit-cad-parts",
    "easyeda2kicad",
    "cdf-pcb-usd",
    # robotics
    "ur-descriptions",
    "franka-description",
    "example-robot-data",
    "mujoco-menagerie",
    "gazebo-fuel",
    "awesome-robot-descriptions",
    "ycb",
    "replicacad",
    "omnigibson-robot-assets",
    "simready-kitchen-mjcf",
    "robocasa",
    "projectsim-simready",
    "robotiq-simready",
    "onrobot-simready-grippers",
    "fanuc-simready",
    "franka-simready",
    "simready-assets",
    "simready-warehouse-01",
    "isaacsim-assets",
    "usdcraft-10k",
    "usdcraft-daily-10k",
    # research
    "nasa-3d-resources",
    "smithsonian-3d",
    "nih-3d",
    "google-scanned-objects",
    "ikea-3d-assembly",
    "omniobject3d",
    "abo-3d-objects",
    "thingi10k",
    "cadgenbench",
    "objaverse",
    "abc-dataset",
    "deepcad",
    "fusion360-gallery",
    "cad-1000-hours",
    "mfcad-plus-plus",
    "shapenet",
    "cad-recode",
    "zero-to-cad",
    "zero-to-cad-100k",
    "text2cad",
    "omni-cad",
    "benchcad",
    "cadengbench",
    "muse",
    "mfcad-vlm",
    "sketchgraphs",
    "tmcad",
    "automate",
    "cadquarry",
    "objaverse-xl",
    "partnet",
    "partnet-mobility",
    "gapartnet",
    "cadengbench-fusion",
    "modelnet",
    "img2cad",
}


# ---------------------------------------------------------------------------
# Catalog / query API
# ---------------------------------------------------------------------------


def test_catalog_names_unique_and_kebab_case():
    names = [source.name for source in BULK_SOURCES]
    assert len(names) == len(set(names))
    for name in names:
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name), name


def test_catalog_contains_all_required_sources():
    assert EXPECTED_NAMES <= {source.name for source in BULK_SOURCES}
    assert len(BULK_SOURCES) == 84
    assert len(list_sources("mechanical")) == 19
    assert len(list_sources("ecad")) == 8
    assert len(list_sources("robotics")) == 21
    assert len(list_sources("research")) == 36


def test_catalog_categories_and_kinds_are_valid():
    assert {source.category for source in BULK_SOURCES} == {
        "mechanical",
        "ecad",
        "robotics",
        "research",
    }
    valid_kinds = {"github_zip", "gitlab_zip", "page_zip", "git_clone", "external"}
    for source in BULK_SOURCES:
        assert source.kind in valid_kinds, source.name
        assert source.title
        assert source.url
        assert source.license
        assert source.formats
        assert source.notes


def test_catalog_fields_and_multi_repo_entries():
    voron = get_source("vorondesign")
    assert voron.kind == "github_zip"
    assert len(voron.repos) == 5
    assert ("VoronDesign/Voron-2", "Voron2.4") in voron.repos
    assert ("VoronDesign/Voron-0", "Voron0.2r1") in voron.repos

    kicad = get_source("kicad-official")
    assert kicad.kind == "gitlab_zip"
    assert kicad.category == "ecad"
    assert len(kicad.repos) == 3

    for name, expected_kind in [
        ("gazebo-fuel", "external"),
        ("smithsonian-3d", "git_clone"),
        ("google-scanned-objects", "git_clone"),
        ("abc-dataset", "external"),
        ("fusion360-gallery", "external"),
        ("deepcad", "external"),
        ("mfcad-plus-plus", "external"),
        ("shapenet", "external"),
        ("cad-recode", "git_clone"),
        ("zero-to-cad", "git_clone"),
        ("zero-to-cad-100k", "git_clone"),
        ("text2cad", "external"),
        ("omni-cad", "git_clone"),
        ("benchcad", "git_clone"),
        ("cadengbench", "git_clone"),
        ("muse", "git_clone"),
        ("mfcad-vlm", "external"),
        ("sketchgraphs", "external"),
        ("tmcad", "external"),
        ("automate", "external"),
        ("cadquarry", "external"),
        ("objaverse-xl", "external"),
        ("partnet", "external"),
        ("partnet-mobility", "external"),
        ("gapartnet", "external"),
        ("cadengbench-fusion", "external"),
        ("modelnet", "external"),
        ("img2cad", "external"),
        ("prusa-i3", "git_clone"),
        ("cdf-pcb-usd", "git_clone"),
        ("ycb", "git_clone"),
        ("replicacad", "git_clone"),
        ("omnigibson-robot-assets", "git_clone"),
        ("simready-kitchen-mjcf", "git_clone"),
        ("robocasa", "git_clone"),
        ("projectsim-simready", "git_clone"),
        ("robotiq-simready", "git_clone"),
        ("onrobot-simready-grippers", "git_clone"),
        ("fanuc-simready", "git_clone"),
        ("franka-simready", "git_clone"),
        ("ikea-3d-assembly", "github_zip"),
        ("simready-assets", "external"),
        ("simready-warehouse-01", "external"),
        ("isaacsim-assets", "external"),
        ("usdcraft-10k", "external"),
        ("usdcraft-daily-10k", "external"),
        ("omniobject3d", "external"),
        ("abo-3d-objects", "external"),
    ]:
        assert get_source(name).kind == expected_kind


def test_source_map_matches_tuple():
    assert set(BULK_SOURCE_MAP) == {source.name for source in BULK_SOURCES}
    for source in BULK_SOURCES:
        assert BULK_SOURCE_MAP[source.name] is source


def test_list_sources_unfiltered_and_filtered():
    all_sources = list_sources()
    assert all_sources == list(BULK_SOURCES)
    assert len(all_sources) == len(BULK_SOURCES)

    ecad = list_sources("ecad")
    assert ecad
    assert all(source.category == "ecad" for source in ecad)
    assert {source.name for source in ecad} == {
        "kicad-official",
        "cdfer-jlcpcb-kicad",
        "jlcparts",
        "cdfer-jlcpcb-parts-db",
        "manufacturer-kicad-repos",
        "adafruit-cad-parts",
        "easyeda2kicad",
        "cdf-pcb-usd",
    }
    mechanical = list_sources("mechanical")
    assert all(source.category == "mechanical" for source in mechanical)
    mechanical_names = {source.name for source in mechanical}
    assert "bolts" in mechanical_names
    assert "openbuilds-step-parts" not in mechanical_names
    robotics = list_sources("robotics")
    assert all(source.category == "robotics" for source in robotics)
    assert "gazebo-fuel" in {source.name for source in robotics}
    assert list_sources("no-such-category") == []


def test_get_source_unknown_raises_helpful_error():
    with pytest.raises(ValueError) as exc_info:
        get_source("not-a-real-source")
    message = str(exc_info.value)
    assert "not-a-real-source" in message
    assert "freecad-library" in message


def test_mechanical_and_ecad_catalog_updates():
    bolts = get_source("bolts")
    assert bolts.title == "BOLTS"
    assert bolts.category == "mechanical"
    assert bolts.kind == "github_zip"
    assert bolts.url == "https://github.com/boltsparts/boltsparts"
    assert bolts.license == "GPL-3.0 repo; LGPL-2.1+ per .blt/data headers; verify distribution"
    assert bolts.formats == ".blt/YAML + FreeCAD/OpenSCAD Python -> CAD"
    assert "47 standard-part classes" in bolts.notes
    assert "BOLTS_archive" in bolts.notes
    assert plan_fetch(bolts) == [
        "https://codeload.github.com/boltsparts/boltsparts/zip/refs/heads/main"
    ]

    adafruit = get_source("adafruit-cad-parts")
    assert adafruit.title == "Adafruit CAD Parts"
    assert adafruit.category == "ecad"
    assert adafruit.kind == "github_zip"
    assert adafruit.url == "https://github.com/adafruit/Adafruit_CAD_Parts"
    assert adafruit.license == "MIT"
    assert adafruit.formats == ".STEP, .STL, .3MF, .F3D (plus F3Z/OBJ/DXF)"
    assert "~491 STEP" in adafruit.notes
    assert plan_fetch(adafruit) == [
        "https://codeload.github.com/adafruit/Adafruit_CAD_Parts/zip/refs/heads/main"
    ]

    assert "openbuilds-step-parts" not in BULK_SOURCE_MAP
    with pytest.raises(ValueError, match="openbuilds-step-parts"):
        get_source("openbuilds-step-parts")


# ---------------------------------------------------------------------------
# plan_fetch
# ---------------------------------------------------------------------------


def test_plan_fetch_github_zip():
    assert plan_fetch(get_source("freecad-library")) == [
        "https://codeload.github.com/FreeCAD/FreeCAD-library/zip/refs/heads/master"
    ]
    voron_plan = plan_fetch(get_source("vorondesign"))
    assert len(voron_plan) == 5
    assert "https://codeload.github.com/VoronDesign/Voron-2/zip/refs/heads/Voron2.4" in voron_plan


def test_plan_fetch_gitlab_zip():
    plan = plan_fetch(get_source("kicad-official"))
    assert plan == [
        "https://gitlab.com/kicad/libraries/kicad-symbols/-/archive/master/"
        "kicad-symbols-master.zip",
        "https://gitlab.com/kicad/libraries/kicad-footprints/-/archive/master/"
        "kicad-footprints-master.zip",
        "https://gitlab.com/kicad/libraries/kicad-packages3D/-/archive/master/"
        "kicad-packages3D-master.zip",
    ]


def test_plan_fetch_page_and_git_clone_and_external():
    page = BulkSource(
        name="custom-page",
        title="Custom Page",
        category="mechanical",
        kind="page_zip",
        url="https://example.com/projectresources/step-parts-library.162",
        license="MIT",
        formats=".STEP (ZIP archive)",
        notes="Synthetic page_zip source",
    )
    assert plan_fetch(page) == ["https://example.com/projectresources/step-parts-library.162"]
    assert plan_fetch(get_source("smithsonian-3d")) == [
        "git clone --depth 1 https://huggingface.co/datasets/hugging-3d/smithsonian-open-access-3d"
    ]
    assert plan_fetch(get_source("cad-1000-hours")) == [
        "git clone --depth 1 https://huggingface.co/datasets/markov-ai/cad-1000-hours"
    ]
    assert plan_fetch(get_source("zero-to-cad")) == [
        "git clone --depth 1 https://huggingface.co/datasets/ADSKAILab/Zero-To-CAD-1m"
    ]
    assert plan_fetch(get_source("zero-to-cad-100k")) == [
        "git clone --depth 1 https://huggingface.co/datasets/ADSKAILab/Zero-To-CAD-100k"
    ]
    assert plan_fetch(get_source("gazebo-fuel")) == []
    assert plan_fetch(get_source("abc-dataset")) == []
    assert plan_fetch(get_source("fusion360-gallery")) == []
    assert plan_fetch(get_source("cad-recode")) == [
        "git clone --depth 1 https://huggingface.co/datasets/filapro/cad-recode-v1.5"
    ]
    assert plan_fetch(get_source("mfcad-plus-plus")) == []
    assert plan_fetch(get_source("deepcad")) == []


def test_cadgenbench_entry_and_plan_fetch():
    source = get_source("cadgenbench")
    assert source.category == "research"
    assert source.kind == "git_clone"
    assert source.url == "https://huggingface.co/datasets/HuggingAI4Engineering/cadgenbench-data"
    assert source.license == "ODC-BY 1.0"
    assert plan_fetch(source) == [
        "git clone --depth 1 https://huggingface.co/datasets/HuggingAI4Engineering/cadgenbench-data"
    ]


def test_plan_fetch_text2cad_and_omni_datasets():
    # Text2CAD is HF-gated (manual acceptance) so it is an external source.
    assert plan_fetch(get_source("text2cad")) == []
    assert plan_fetch(get_source("omni-cad")) == [
        "git clone --depth 1 https://huggingface.co/datasets/jingwei-xu-00/Omni-CAD"
    ]


def test_dataset_expansion_entries():
    benchcad = get_source("benchcad")
    assert benchcad.category == "research"
    assert benchcad.kind == "git_clone"
    assert benchcad.url == "https://huggingface.co/datasets/BenchCAD/BenchCAD"
    assert benchcad.license == "CC BY 4.0"
    assert plan_fetch(benchcad) == [
        "git clone --depth 1 https://huggingface.co/datasets/BenchCAD/BenchCAD"
    ]

    cadengbench = get_source("cadengbench")
    assert cadengbench.kind == "git_clone"
    assert cadengbench.url == "https://huggingface.co/datasets/cadengbench/CADEngBench"
    assert cadengbench.license == "CC BY 4.0"
    assert "DO NOT TRAIN" in cadengbench.notes
    assert "canary" in cadengbench.notes
    assert plan_fetch(cadengbench) == [
        "git clone --depth 1 https://huggingface.co/datasets/cadengbench/CADEngBench"
    ]

    muse = get_source("muse")
    assert muse.kind == "git_clone"
    assert muse.url == "https://huggingface.co/datasets/dongxiaoyu/MUSE"
    assert muse.license == "CC BY 4.0"
    assert plan_fetch(muse) == [
        "git clone --depth 1 https://huggingface.co/datasets/dongxiaoyu/MUSE"
    ]

    for name in [
        "mfcad-vlm",
        "sketchgraphs",
        "tmcad",
        "automate",
        "cadquarry",
        "objaverse-xl",
        "partnet",
        "partnet-mobility",
        "gapartnet",
        "cadengbench-fusion",
        "modelnet",
        "img2cad",
    ]:
        source = get_source(name)
        assert source.category == "research"
        assert source.kind == "external", name
        assert plan_fetch(source) == []

    assert "14038050" in get_source("mfcad-vlm").url
    assert get_source("mfcad-vlm").license == "CC BY 4.0"
    assert "Onshape Terms of Use 1.g.ii" in get_source("sketchgraphs").license
    assert "MIT" in get_source("sketchgraphs").license
    assert "GPL-3.0" in get_source("tmcad").license
    assert "7776208" in get_source("automate").url
    assert "CC0" in get_source("automate").license
    assert "discrepancy" in get_source("automate").notes
    cadquarry = get_source("cadquarry")
    assert "CC0-1.0" in cadquarry.license
    assert "Apache-2.0" in cadquarry.license
    assert "NEVER git_clone" in cadquarry.notes
    assert "Objaverse-XL" == get_source("objaverse-xl").title
    assert "ODC-BY" in get_source("objaverse-xl").license
    assert "PartNet-archive" in get_source("partnet").url
    assert "PartNetMobility" in get_source("partnet-mobility").url
    assert "CC BY-NC 4.0" in get_source("gapartnet").license
    assert "CADEngBench-Fusion" in get_source("cadengbench-fusion").url
    assert "Academic research only" in get_source("modelnet").license
    assert "PartNet" in get_source("img2cad").license
    assert "MIT" in get_source("img2cad").license


def test_physical_ai_robotics_entries():
    for name in [
        "ycb",
        "replicacad",
        "omnigibson-robot-assets",
        "simready-kitchen-mjcf",
        "robocasa",
        "projectsim-simready",
        "robotiq-simready",
        "onrobot-simready-grippers",
        "fanuc-simready",
        "franka-simready",
    ]:
        source = get_source(name)
        assert source.category == "robotics", name
        assert source.kind == "git_clone", name
        assert source.url.startswith("https://huggingface.co/datasets/"), name
        assert plan_fetch(source) == [f"git clone --depth 1 {source.url}"]

    assert get_source("cdf-pcb-usd").category == "ecad"
    assert get_source("cdf-pcb-usd").kind == "git_clone"
    assert get_source("omnigibson-robot-assets").license == "MIT"
    assert get_source("fanuc-simready").license == "Apache-2.0"
    assert "CC-BY" in get_source("robocasa").license
    assert "not STEP" in get_source("projectsim-simready").notes
    assert "NEVER git_clone" in get_source("simready-assets").notes

    ikea = get_source("ikea-3d-assembly")
    assert ikea.category == "research"
    assert ikea.kind == "github_zip"
    assert ikea.license == "CC BY-NC-SA 4.0 (non-commercial; share-alike)"
    assert plan_fetch(ikea) == [
        "https://codeload.github.com/IKEA/IKEA3DAssemblyDataset/zip/refs/heads/main"
    ]

    for name in [
        "simready-assets",
        "simready-warehouse-01",
        "isaacsim-assets",
        "usdcraft-10k",
        "usdcraft-daily-10k",
    ]:
        source = get_source(name)
        assert source.category == "robotics", name
        assert source.kind == "external", name
        assert plan_fetch(source) == []

    for name in ["omniobject3d", "abo-3d-objects"]:
        source = get_source(name)
        assert source.category == "research", name
        assert source.kind == "external", name
        assert plan_fetch(source) == []

    assert "Mixed per-package" in get_source("isaacsim-assets").license
    assert get_source("usdcraft-10k").license == "Apache-2.0"
    assert get_source("usdcraft-daily-10k").license == "Apache-2.0"
    assert "CC BY 4.0" in get_source("omniobject3d").license
    assert "Amazon" in get_source("abo-3d-objects").license


def test_existing_dataset_metadata_corrections():
    shapenet = get_source("shapenet")
    assert shapenet.url == "https://huggingface.co/datasets/ShapeNet/ShapeNetCore"
    assert "Non-commercial research/education only" in shapenet.license
    for phrase in ["PI/advisor", "affiliation", "purpose", "country", "checkbox"]:
        assert phrase in shapenet.notes

    abc = get_source("abc-dataset")
    assert abc.license == (
        "No explicit open license; copyright creators; Onshape Terms of Use 1.g.ii; "
        "commercial use unclear"
    )

    omni = get_source("omni-cad")
    assert "DeepCAD" in omni.notes
    assert "upstream provenance" in omni.notes

    cad1000 = get_source("cad-1000-hours")
    assert cad1000.kind == "git_clone"
    assert "~442 GB" in cad1000.notes
    assert "selective" in cad1000.notes

    ztc100k = get_source("zero-to-cad-100k")
    assert "selective" in ztc100k.notes


def test_plan_fetch_parses_repo_from_url_when_repos_empty():
    gh = BulkSource(
        name="custom-gh",
        title="Custom GH",
        category="mechanical",
        kind="github_zip",
        url="https://github.com/foo/bar.git",
        license="MIT",
        formats="STEP",
        notes="",
    )
    assert plan_fetch(gh) == ["https://codeload.github.com/foo/bar/zip/refs/heads/main"]
    gl = BulkSource(
        name="custom-gl",
        title="Custom GL",
        category="ecad",
        kind="gitlab_zip",
        url="https://gitlab.com/group/sub/repo",
        license="MIT",
        formats="STEP",
        notes="",
    )
    assert plan_fetch(gl) == ["https://gitlab.com/group/sub/repo/-/archive/main/repo-main.zip"]


def test_plan_fetch_unknown_kind_raises():
    weird = BulkSource(
        name="weird",
        title="Weird",
        category="mechanical",
        kind="ftp",
        url="ftp://example.com",
        license="MIT",
        formats="",
        notes="",
    )
    with pytest.raises(RuntimeError, match="Unknown bulk source kind"):
        plan_fetch(weird)


# ---------------------------------------------------------------------------
# dry_run / external
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dry_run_returns_empty_without_network_or_filesystem(tmp_path, httpx_mock):
    result = await fetch_source("freecad-library", tmp_path, dry_run=True)
    assert result == []
    assert not (tmp_path / "freecad-library").exists()
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_external_source_raises_runtime_error(tmp_path):
    with pytest.raises(RuntimeError) as exc_info:
        await fetch_source("gazebo-fuel", tmp_path)
    message = str(exc_info.value)
    assert "manual/external" in message
    assert "https://app.gazebosim.org/fuel" in message
    assert "gz fuel download" in message
    assert not (tmp_path / "gazebo-fuel").exists()


# ---------------------------------------------------------------------------
# github_zip
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fetch_github_zip_extracts_and_strips_top_dir(tmp_path, httpx_mock):
    payload = _zip_bytes(
        {
            "FreeCAD-library-master/parts/bracket.FCStd": b"fcstd-data",
            "FreeCAD-library-master/parts/bracket.step": b"step-data",
            "FreeCAD-library-master/README.md": b"readme",
        }
    )
    httpx_mock.add_response(
        url="https://codeload.github.com/FreeCAD/FreeCAD-library/zip/refs/heads/master",
        method="GET",
        content=payload,
    )

    paths = await fetch_source("freecad-library", tmp_path)

    target = tmp_path / "freecad-library" / "FreeCAD-library"
    assert paths == [target]
    assert (target / "parts" / "bracket.step").read_bytes() == b"step-data"
    assert (target / "parts" / "bracket.FCStd").read_bytes() == b"fcstd-data"
    assert (target / "README.md").read_bytes() == b"readme"
    assert not (target / "FreeCAD-library-master").exists()
    assert not list(target.parent.glob("*.download.zip"))


@pytest.mark.asyncio
async def test_fetch_github_zip_multi_repo(tmp_path, httpx_mock):
    for repo, ref in [
        ("VoronDesign/Voron-2", "Voron2.4"),
        ("VoronDesign/Voron-Trident", "main"),
        ("VoronDesign/Voron-0", "Voron0.2r1"),
        ("VoronDesign/Voron-Stealthburner", "main"),
        ("VoronDesign/VoronUsers", "main"),
    ]:
        name = repo.rsplit("/", 1)[-1]
        httpx_mock.add_response(
            url=f"https://codeload.github.com/{repo}/zip/refs/heads/{ref}",
            method="GET",
            content=_zip_bytes({f"{name}-{ref}/{name}.step": b"step"}),
        )

    paths = await fetch_source("vorondesign", tmp_path)

    root = tmp_path / "vorondesign"
    assert len(paths) == 5
    for repo in [
        "Voron-2",
        "Voron-Trident",
        "Voron-0",
        "Voron-Stealthburner",
        "VoronUsers",
    ]:
        target = root / repo
        assert target in paths
        assert (target / f"{repo}.step").read_bytes() == b"step"


# ---------------------------------------------------------------------------
# gitlab_zip
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fetch_gitlab_zip(tmp_path, httpx_mock):
    for repo in ["kicad-symbols", "kicad-footprints", "kicad-packages3D"]:
        httpx_mock.add_response(
            url=f"https://gitlab.com/kicad/libraries/{repo}/-/archive/master/{repo}-master.zip",
            method="GET",
            content=_zip_bytes({f"{repo}-master/{repo}.txt": repo.encode()}),
        )

    paths = await fetch_source("kicad-official", tmp_path)

    root = tmp_path / "kicad-official"
    assert len(paths) == 3
    for repo in ["kicad-symbols", "kicad-footprints", "kicad-packages3D"]:
        target = root / repo
        assert target in paths
        assert (target / f"{repo}.txt").read_bytes() == repo.encode()


# ---------------------------------------------------------------------------
# page_zip
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "href, resolved_url",
    [
        (
            "https://cdn.example.com/files/step-library.zip",
            "https://cdn.example.com/files/step-library.zip",
        ),
        (
            "../files/step-library.zip",
            "https://example.com/files/step-library.zip",
        ),
    ],
)
async def test_fetch_page_zip_links(tmp_path, httpx_mock, monkeypatch, href, resolved_url):
    page_url = "https://example.com/projectresources/step-parts-library.162"
    source = _page_zip_source(url=page_url)
    monkeypatch.setitem(BULK_SOURCE_MAP, source.name, source)
    httpx_mock.add_response(
        url=page_url,
        method="GET",
        content=(
            f'<html><body><a href="/other">x</a><a href="{href}">STEP library ZIP</a></body></html>'
        ).encode(),
        headers={"Content-Type": "text/html"},
    )
    httpx_mock.add_response(
        url=resolved_url,
        method="GET",
        content=_zip_bytes({"step-library/extrusions/2020.step": b"step"}),
    )

    paths = await fetch_source(source.name, tmp_path)

    root = tmp_path / source.name
    assert paths == [root]
    assert (root / "extrusions" / "2020.step").read_bytes() == b"step"


@pytest.mark.asyncio
async def test_fetch_page_zip_without_zip_link_raises(tmp_path, httpx_mock, monkeypatch):
    page_url = "https://example.com/projectresources/step-parts-library.162"
    source = _page_zip_source(url=page_url)
    monkeypatch.setitem(BULK_SOURCE_MAP, source.name, source)
    httpx_mock.add_response(
        url=page_url,
        method="GET",
        content=b"<html><body>no links here</body></html>",
        headers={"Content-Type": "text/html"},
    )

    with pytest.raises(RuntimeError, match=r"No \.zip link found"):
        await fetch_source(source.name, tmp_path)


# ---------------------------------------------------------------------------
# git_clone
# ---------------------------------------------------------------------------


class _FakeProc:
    def __init__(self, returncode: int, stderr: bytes) -> None:
        self.returncode = returncode
        self._stderr = stderr

    async def communicate(self) -> tuple[bytes, bytes]:
        return b"", self._stderr


@pytest.mark.asyncio
async def test_fetch_git_clone_success(tmp_path, monkeypatch):
    calls: list[tuple] = []

    async def fake_exec(*args, **kwargs):
        calls.append((args, kwargs))
        # Simulate git cloning into the final argument path.
        Path(args[-1]).mkdir(parents=True, exist_ok=True)
        (Path(args[-1]) / "part.stl").write_bytes(b"stl")
        return _FakeProc(0, b"")

    monkeypatch.setattr(bulk.asyncio, "create_subprocess_exec", fake_exec)

    paths = await fetch_source("prusa-i3", tmp_path)

    target = tmp_path / "prusa-i3" / "Original-Prusa-i3"
    assert paths == [target]
    assert (target / "part.stl").read_bytes() == b"stl"
    assert len(calls) == 1
    args, _ = calls[0]
    assert args[:5] == (
        "git",
        "clone",
        "--depth",
        "1",
        "https://github.com/prusa3d/Original-Prusa-i3",
    )
    assert args[5] == str(target)


@pytest.mark.asyncio
async def test_fetch_git_clone_failure_raises_with_stderr(tmp_path, monkeypatch):
    async def fake_exec(*args, **kwargs):
        return _FakeProc(1, b"fatal: repository not found\n")

    monkeypatch.setattr(bulk.asyncio, "create_subprocess_exec", fake_exec)

    with pytest.raises(RuntimeError, match="repository not found"):
        await fetch_source("prusa-i3", tmp_path)


@pytest.mark.asyncio
async def test_fetch_git_clone_force_removes_existing(tmp_path, monkeypatch):
    target = tmp_path / "prusa-i3" / "Original-Prusa-i3"
    target.mkdir(parents=True)
    stale = target / "stale.txt"
    stale.write_text("old")

    async def fake_exec(*args, **kwargs):
        Path(args[-1]).mkdir(parents=True, exist_ok=True)
        (Path(args[-1]) / "fresh.txt").write_text("new")
        return _FakeProc(0, b"")

    monkeypatch.setattr(bulk.asyncio, "create_subprocess_exec", fake_exec)

    paths = await fetch_source("prusa-i3", tmp_path, force=True)

    assert paths == [target]
    assert not stale.exists()
    assert (target / "fresh.txt").read_text() == "new"


# ---------------------------------------------------------------------------
# include filtering, traversal rejection, existing target / force
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fetch_include_filter(tmp_path, httpx_mock):
    payload = _zip_bytes(
        {
            "FreeCAD-library-master/parts/a.step": b"a",
            "FreeCAD-library-master/parts/b.stl": b"b",
            "FreeCAD-library-master/README.md": b"readme",
        }
    )
    httpx_mock.add_response(
        url="https://codeload.github.com/FreeCAD/FreeCAD-library/zip/refs/heads/master",
        method="GET",
        content=payload,
    )

    paths = await fetch_source("freecad-library", tmp_path, include=("*.step",))

    target = tmp_path / "freecad-library" / "FreeCAD-library"
    assert paths == [target]
    assert (target / "parts" / "a.step").exists()
    assert not (target / "parts" / "b.stl").exists()
    assert not (target / "README.md").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_member", ["../evil.txt", "top/../../evil.txt", "/abs.txt"])
async def test_fetch_rejects_path_traversal(tmp_path, httpx_mock, bad_member):
    payload = _zip_bytes(
        {
            bad_member: b"evil",
            "FreeCAD-library-master/good.step": b"good",
        }
    )
    httpx_mock.add_response(
        url="https://codeload.github.com/FreeCAD/FreeCAD-library/zip/refs/heads/master",
        method="GET",
        content=payload,
    )

    with pytest.raises(ValueError, match="Unsafe ZIP member"):
        await fetch_source("freecad-library", tmp_path)

    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "freecad-library" / "evil.txt").exists()


@pytest.mark.asyncio
async def test_existing_target_skipped_without_force(tmp_path, httpx_mock):
    url = "https://codeload.github.com/FreeCAD/FreeCAD-library/zip/refs/heads/master"
    httpx_mock.add_response(
        url=url,
        method="GET",
        content=_zip_bytes({"FreeCAD-library-master/file.step": b"first"}),
    )

    first = await fetch_source("freecad-library", tmp_path)
    target = first[0]
    assert (target / "file.step").read_bytes() == b"first"
    (target / "local-extra.txt").write_text("keep me")

    # No HTTP responses registered: a second fetch must not hit the network.
    second = await fetch_source("freecad-library", tmp_path)
    assert second == [target]
    assert (target / "file.step").read_bytes() == b"first"
    assert (target / "local-extra.txt").exists()


@pytest.mark.asyncio
async def test_force_replaces_existing_target(tmp_path, httpx_mock):
    url = "https://codeload.github.com/FreeCAD/FreeCAD-library/zip/refs/heads/master"
    httpx_mock.add_response(
        url=url,
        method="GET",
        content=_zip_bytes({"FreeCAD-library-master/file.step": b"first"}),
    )
    first = await fetch_source("freecad-library", tmp_path)
    target = first[0]
    (target / "stale.txt").write_text("stale")

    httpx_mock.add_response(
        url=url,
        method="GET",
        content=_zip_bytes({"FreeCAD-library-master/file.step": b"second"}),
    )
    second = await fetch_source("freecad-library", tmp_path, force=True)

    assert second == [target]
    assert (target / "file.step").read_bytes() == b"second"
    assert not (target / "stale.txt").exists()


@pytest.mark.asyncio
async def test_page_zip_existing_root_skipped_without_force(tmp_path, httpx_mock, monkeypatch):
    source = _page_zip_source()
    monkeypatch.setitem(BULK_SOURCE_MAP, source.name, source)
    root = tmp_path / source.name
    root.mkdir(parents=True)
    (root / "existing.step").write_text("old")

    paths = await fetch_source(source.name, tmp_path)
    assert paths == [root]
    assert (root / "existing.step").read_text() == "old"


@pytest.mark.asyncio
async def test_unknown_kind_via_map_raises(tmp_path, monkeypatch):
    weird = BulkSource(
        name="weird",
        title="Weird",
        category="mechanical",
        kind="ftp",
        url="ftp://example.com",
        license="MIT",
        formats="",
        notes="",
    )
    monkeypatch.setitem(BULK_SOURCE_MAP, "weird", weird)
    with pytest.raises(RuntimeError, match="Unknown bulk source kind"):
        await fetch_source("weird", tmp_path)
