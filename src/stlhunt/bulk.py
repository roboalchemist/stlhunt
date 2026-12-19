"""Bulk open-license CAD/ECAD/robotics/dataset source catalog and fetch engine.

Catalog entries come from the open bulk-prefetch tier of the MCAD model-sources
guide: repositories and downloads that may be mirrored or cached under their
stated open licenses (attribution/share-alike obligations still apply). Proprietary
vendor and marketplace catalogs are deliberately excluded.
"""

from __future__ import annotations

import asyncio
import fnmatch
import html
import logging
import re
import shutil
import urllib.parse
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from stlhunt.http_client import HTTPClient

logger = logging.getLogger(__name__)

_ZIP_HREF_RE = re.compile(
    r"""href\s*=\s*["']([^"']+?\.zip(?:[?#][^"']*)?)["']""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BulkSource:
    """One open bulk-prefetch source in the catalog."""

    name: str
    title: str
    category: str
    kind: str
    url: str
    license: str
    formats: str
    notes: str
    repos: tuple[tuple[str, str], ...] = ()


def _gh(
    name: str,
    title: str,
    category: str,
    repo: str,
    ref: str,
    license: str,
    formats: str,
    notes: str,
    *,
    kind: str = "github_zip",
    url: str | None = None,
    repos: tuple[tuple[str, str], ...] | None = None,
) -> BulkSource:
    return BulkSource(
        name=name,
        title=title,
        category=category,
        kind=kind,
        url=url or f"https://github.com/{repo}",
        license=license,
        formats=formats,
        notes=notes,
        repos=repos if repos is not None else ((repo, ref),),
    )


BULK_SOURCES: tuple[BulkSource, ...] = (
    # ------------------------------------------------------------------
    # Mechanical parts and generators
    # ------------------------------------------------------------------
    _gh(
        "freecad-library",
        "FreeCAD-library",
        "mechanical",
        "FreeCAD/FreeCAD-library",
        "master",
        "CC-BY-3.0 assets (attribution); LGPL-2.1+ code",
        ".FCStd, .STEP, .STL",
        "~8,700 parts (~5-6 GB); sparse/blobless clone or raw files recommended",
    ),
    _gh(
        "bolts",
        "BOLTS",
        "mechanical",
        "boltsparts/boltsparts",
        "main",
        "GPL-3.0 repo; LGPL-2.1+ per .blt/data headers; verify distribution",
        ".blt/YAML + FreeCAD/OpenSCAD Python -> CAD",
        "47 standard-part classes (fasteners, nuts, washers, bearings, extrusions/profiles, "
        "pipes/flanges, vacuum, batteries); v0.4.1 release on boltsparts/BOLTS_archive",
    ),
    _gh(
        "bd-warehouse",
        "bd_warehouse",
        "mechanical",
        "build123d/bd_warehouse",
        "main",
        "Apache-2.0",
        "Python -> STEP/STL",
        "Fasteners, bearings, bushings, pipes/flanges, gears, sprockets, threads, "
        "O-rings, retaining rings, OpenBuilds parts",
    ),
    _gh(
        "cq-warehouse",
        "cq_warehouse",
        "mechanical",
        "gumyr/cq_warehouse",
        "main",
        "Apache-2.0",
        "Python -> STEP/STL",
        "CadQuery fasteners, bearings, threads, sprockets, chains, boxes",
    ),
    _gh(
        "cq-gears",
        "cq_gears",
        "mechanical",
        "meadiode/cq_gears",
        "main",
        "Apache-2.0",
        "Python -> STEP/STL",
        "Spur/helical/bevel/planetary gears",
    ),
    _gh(
        "py-gearworks",
        "py_gearworks",
        "mechanical",
        "GarryBGoode/py_gearworks",
        "main",
        "Apache-2.0",
        "Python -> STEP/STL",
        "Spur/helical/bevel/planetary gears",
    ),
    _gh(
        "cqgridfinity",
        "cqgridfinity",
        "mechanical",
        "michaelgale/cq-gridfinity",
        "main",
        "MIT",
        "Python -> STEP/STL",
        "Gridfinity bins/baseplates/spacers",
    ),
    _gh(
        "partcad",
        "PartCAD",
        "mechanical",
        "partcad/partcad",
        "devel",
        "Apache-2.0 (tool code); per-package licenses",
        "CAD packages (CadQuery/build123d/OpenSCAD/BOSL2)",
        "CAD package manager + registry + MCP; per-package licenses vary",
        url="https://github.com/partcad/partcad",
    ),
    _gh(
        "freecad-fastenerswb",
        "FreeCAD Fasteners WB",
        "mechanical",
        "shaise/FreeCAD_FastenersWB",
        "master",
        "LGPL-2.1 (current)",
        "FreeCAD addon -> STEP/STL",
        "ISO/DIN/EN/ASME fasteners, nuts, washers, pins, T-slot nuts",
    ),
    _gh(
        "fcgear",
        "FCGear",
        "mechanical",
        "looooo/freecad.gears",
        "master",
        "GPL-3.0",
        "FreeCAD workbench / Python",
        "Involute/cycloid spur, helical, rack, bevel, worm, timing gears",
    ),
    _gh(
        "bosl2",
        "BOSL2",
        "mechanical",
        "BelfrySCAD/BOSL2",
        "master",
        "BSD-2-Clause",
        "OpenSCAD include",
        "OpenSCAD screws/threads/gears/bearings/NEMA/joiners/attachments",
    ),
    _gh(
        "openscad-mcad",
        "OpenSCAD MCAD",
        "mechanical",
        "openscad/MCAD",
        "master",
        "LGPL-2.1",
        "OpenSCAD include",
        "OpenSCAD gears/nuts/bolts/bearings/motors",
    ),
    _gh(
        "nopscadlib",
        "NopSCADlib",
        "mechanical",
        "nophead/NopSCADlib",
        "master",
        "GPL-3.0",
        "OpenSCAD include",
        "Large OpenSCAD vitamins: fasteners, bearings, motors, fans, extrusion, printers",
    ),
    _gh(
        "threads-scad",
        "threads.scad",
        "mechanical",
        "rcolyer/threads-scad",
        "master",
        "CC0",
        "OpenSCAD include",
        "Metric/imperial threads, holes, screws",
    ),
    _gh(
        "gridfinity-rebuilt-openscad",
        "gridfinity-rebuilt-openscad",
        "mechanical",
        "kennetek/gridfinity-rebuilt-openscad",
        "main",
        "MIT",
        "OpenSCAD CLI",
        "Parametric Gridfinity bins/baseplates",
    ),
    _gh(
        "vorondesign",
        "VoronDesign repos",
        "mechanical",
        "VoronDesign/Voron-2",
        "Voron2.4",
        "GPL-3.0",
        "STL, STEP, F3D, DXF",
        "Complete 3D-printer mechanical designs (multi-repo)",
        url="https://github.com/VoronDesign",
        repos=(
            ("VoronDesign/Voron-2", "Voron2.4"),
            ("VoronDesign/Voron-Trident", "main"),
            ("VoronDesign/Voron-0", "Voron0.2r1"),
            ("VoronDesign/Voron-Stealthburner", "main"),
            ("VoronDesign/VoronUsers", "main"),
        ),
    ),
    _gh(
        "prusa-i3",
        "Prusa i3",
        "mechanical",
        "prusa3d/Original-Prusa-i3",
        "MK3S",
        "GPL-2.0",
        "STL, SCAD, STEP, DXF",
        "Printer parts; git clone recommended",
        kind="git_clone",
        url="https://github.com/prusa3d/Original-Prusa-i3",
    ),
    _gh(
        "open-source-ecology",
        "Open Source Ecology",
        "mechanical",
        "OpenSourceEcology/3D-Printer-Part-Library",
        "master",
        "CC-BY-SA-4.0 / CERN OHL-S-2.0 per repo",
        "FreeCAD, SCAD, DXF",
        "CEB press, LifeTrac, 3D-printer part library (multi-repo; per-repo license)",
        url="https://github.com/OpenSourceEcology",
        repos=(
            ("OpenSourceEcology/3D-Printer-Part-Library", "master"),
            ("OpenSourceEcology/CEB-Press", "master"),
            ("OpenSourceEcology/LifeTrac", "main"),
        ),
    ),
    _gh(
        "sparkfun-3d-models",
        "SparkFun 3D_Models",
        "mechanical",
        "sparkfun/3D_Models",
        "master",
        "CC-BY-SA 4.0",
        "STEP, IGES, STL + source",
        "Board/product models",
    ),
    # ------------------------------------------------------------------
    # ECAD / electronic component models
    # ------------------------------------------------------------------
    BulkSource(
        name="kicad-official",
        title="KiCad official libraries",
        category="ecad",
        kind="gitlab_zip",
        url="https://gitlab.com/kicad/libraries",
        license="CC-BY-SA-4.0 with KiCad Libraries Exception",
        formats=".kicad_sym, .kicad_mod, STEP, WRL",
        notes="Official KiCad symbols, footprints and 3D packages (multi-repo)",
        repos=(
            ("kicad/libraries/kicad-symbols", "master"),
            ("kicad/libraries/kicad-footprints", "master"),
            ("kicad/libraries/kicad-packages3D", "master"),
        ),
    ),
    _gh(
        "cdfer-jlcpcb-kicad",
        "CDFER JLCPCB KiCad Library",
        "ecad",
        "CDFER/JLCPCB-Kicad-Library",
        "main",
        "Inherits EasyEDA/JLCPCB terms - verify",
        ".kicad_sym, .kicad_mod, .STEP",
        "Prebuilt KiCad symbols/footprints/STEP for JLCPCB basic/preferred parts",
    ),
    _gh(
        "jlcparts",
        "jlcparts",
        "ecad",
        "yaqwsx/jlcparts",
        "master",
        "Code MIT; data rights review required",
        "SQLite (~600 MB split zip, ~5 GB extracted)",
        "Full JLCPCB catalog SQLite; bulk cache.zip at yaqwsx.github.io/jlcparts/data/cache.zip",
    ),
    _gh(
        "cdfer-jlcpcb-parts-db",
        "CDFER JLCPCB parts database",
        "ecad",
        "CDFER/jlcpcb-parts-database",
        "main",
        "Verify",
        "SQLite (~1 GB), CSV",
        "Daily filtered JLCPCB parts database; direct download",
    ),
    _gh(
        "manufacturer-kicad-repos",
        "Manufacturer KiCad libraries",
        "ecad",
        "espressif/kicad-libraries",
        "main",
        "Per repo (often CC-BY-SA exception)",
        ".kicad_sym, .kicad_mod, STEP",
        "Vendor symbols/footprints/3D; Espressif, Adafruit and SparkFun also publish "
        "vendor KiCad repos",
    ),
    _gh(
        "adafruit-cad-parts",
        "Adafruit CAD Parts",
        "ecad",
        "adafruit/Adafruit_CAD_Parts",
        "main",
        "MIT",
        ".STEP, .STL, .3MF, .F3D (plus F3Z/OBJ/DXF)",
        "~491 STEP, 340 STL, 94 3MF, 478 F3D, 19 F3Z; Adafruit boards/components; active Dec 2026",
    ),
    _gh(
        "easyeda2kicad",
        "easyeda2kicad",
        "ecad",
        "uPesy/easyeda2kicad.py",
        "master",
        "AGPL-3.0 tool; EasyEDA library restrictions apply",
        "KiCad symbol/footprint/STEP/WRL",
        "By LCSC ID: easyeda2kicad --full --lcsc_id=C2040; fetches from EasyEDA endpoints",
    ),
    BulkSource(
        name="cdf-pcb-usd",
        title="NVIDIA CDF PCB USD Dataset",
        category="ecad",
        kind="git_clone",
        url="https://huggingface.co/datasets/nvidia/cdf-pcb-usd-dataset",
        license="CC BY 4.0 (attribution required)",
        formats="OpenUSD (ZIP packages)",
        notes=(
            "Hugging Face dataset (~82 MB): two OpenUSD PCB assembly packages "
            "(ICT/Artix) derived from KiCad sources; simulation/rendering USD, "
            "not KiCad footprints or STEP"
        ),
    ),
    # ------------------------------------------------------------------
    # Robotics / simulation
    # ------------------------------------------------------------------
    _gh(
        "ur-descriptions",
        "UR descriptions",
        "robotics",
        "UniversalRobots/Universal_Robots_ROS2_Description",
        "rolling",
        "BSD-3 for most; newer meshes under UR graphical documentation terms",
        "URDF/Xacro + STL/DAE",
        "UR3/5/10/20/30 + g-series robot descriptions",
    ),
    _gh(
        "franka-description",
        "Franka description",
        "robotics",
        "frankarobotics/franka_description",
        "main",
        "Apache-2.0",
        "URDF/Xacro + DAE/STL",
        "FR3/FP3/Panda descriptions; Docker helper for URDF generation",
    ),
    _gh(
        "example-robot-data",
        "example-robot-data",
        "robotics",
        "Gepetto/example-robot-data",
        "devel",
        "BSD-3 / BSD-2 per repo",
        "URDF + meshes",
        "Panda, UR, TIAGo, Solo, Talos",
    ),
    _gh(
        "mujoco-menagerie",
        "MuJoCo Menagerie",
        "robotics",
        "google-deepmind/mujoco_menagerie",
        "main",
        "Per-model licenses - check each dir",
        "MJCF + STL/OBJ",
        "Curated robot models for MuJoCo",
    ),
    BulkSource(
        name="gazebo-fuel",
        title="Gazebo Fuel",
        category="robotics",
        kind="external",
        url="https://app.gazebosim.org/fuel",
        license="Per-model licenses",
        formats="SDF models/worlds + DAE/STL/OBJ",
        notes="External/manual source: use `gz fuel download`; per-model licenses",
    ),
    _gh(
        "awesome-robot-descriptions",
        "awesome-robot-descriptions",
        "robotics",
        "robot-descriptions/awesome-robot-descriptions",
        "main",
        "CC0 list; models vary",
        "URDF/Xacro/MJCF index",
        "Index of robot descriptions",
    ),
    BulkSource(
        name="ycb",
        title="YCB Object and Model Set (Habitat)",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/ai-habitat/ycb",
        license="CC BY 4.0 (attribution required)",
        formats="GLB, OBJ/collision meshes, JSON configs",
        notes=(
            "Hugging Face dataset (~0.5 GB main tree, 317 files): 80+ scanned "
            "household objects/tools/food for robotics benchmarking; official "
            "YCB S3 bucket s3://ycb-benchmarks; scans, not engineering CAD/STEP; "
            "fixed-mesh mirror ll4ma-lab/ycb-fixed-meshes (~3 GB)"
        ),
    ),
    BulkSource(
        name="replicacad",
        title="ReplicaCAD (Habitat)",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/ai-habitat/ReplicaCAD_dataset",
        license="CC BY 4.0 (attribution required)",
        formats="GLB/OBJ, URDF, JSON",
        notes=(
            "Hugging Face dataset (~0.16 GB main tree): 197 objects + 12 URDF "
            "articulated fixtures + room scenes for Habitat/ManiSkill; larger "
            "haosulab/ReplicaCAD variant (~1.67 GB); not CAD/STEP"
        ),
    ),
    BulkSource(
        name="omnigibson-robot-assets",
        title="OmniGibson Robot Assets",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/behavior-1k/omnigibson-robot-assets",
        license="MIT",
        formats="OBJ, STL, DAE, URDF, XACRO, USD",
        notes=(
            "Hugging Face dataset (~2.93 GB main tree, 3,694 files): robot "
            "descriptions and state meshes; separate from the non-commercial "
            "encrypted BEHAVIOR-1K data bundle (behavior-1k/zipped-datasets)"
        ),
    ),
    BulkSource(
        name="simready-kitchen-mjcf",
        title="NVIDIA Kitchen Objects/Fixtures (MJCF)",
        category="robotics",
        kind="git_clone",
        url=(
            "https://huggingface.co/datasets/"
            "nvidia/PhysicalAI-Robotics-Manipulation-Objects-Kitchen-MJCF"
        ),
        license="CC BY 4.0 (attribution required)",
        formats="MJCF (ZIP assets)",
        notes=(
            "Hugging Face dataset (~1.32 GB main tree): 86 zips of kitchen "
            "fixtures/objects (stoves, microwaves, ovens, cookware, cups) as "
            "MuJoCo MJCF assets; complements MuJoCo Menagerie"
        ),
    ),
    BulkSource(
        name="robocasa",
        title="RoboCasa (ManiSkill/SAPIEN port)",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/haosulab/RoboCasa",
        license="MIT dataset card; CC-BY 4.0 assets",
        formats="ZIP -> GLB, URDF, textures, JSON",
        notes=(
            "Hugging Face dataset (~3.73 GB main tree, single zip): kitchen "
            "fixtures/objects for RoboCasa simulation; official robocasa assets "
            "are ~10 GB via robocasa.scripts.download_kitchen_assets (Box links); "
            "not STEP/CAD"
        ),
    ),
    BulkSource(
        name="projectsim-simready",
        title="ProjectSim SimReady Assets",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/projectsim/simready-assets",
        license="CC BY 4.0 (attribution required)",
        formats="OpenUSD, JSON, MDL, PNG",
        notes=(
            "Hugging Face dataset (~10.30 GB main tree): 449 SimReady assets, "
            "267 with moving parts (caps, hinged lids, triggers, doors, latches, "
            "wheels, levers) incl. ISO 4017 bolts M10-M20; OpenUSD, not STEP"
        ),
    ),
    BulkSource(
        name="robotiq-simready",
        title="Robotiq SimReady Assets",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/Robotiq-Official/simready-assets",
        license="CC BY 4.0 (attribution required)",
        formats="OpenUSD",
        notes=(
            "Hugging Face dataset (~28 MB main tree): Robotiq gripper SimReady "
            "USD packages from Robotiq; simulation assets, not CAD/STEP"
        ),
    ),
    BulkSource(
        name="onrobot-simready-grippers",
        title="OnRobot SimReady Grippers",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/onrobot/simready-grippers",
        license="CC BY 4.0 (attribution required)",
        formats="OpenUSD + PhysX examples",
        notes=(
            "Hugging Face dataset (~80 MB main tree): OnRobot RG2/RG6/2FG7/2FG14 "
            "gripper SimReady USD packages; simulation assets, not CAD/STEP"
        ),
    ),
    BulkSource(
        name="fanuc-simready",
        title="FANUC SimReady Assets",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/FANUC-CORPORATION/SimReady-Assets",
        license="Apache-2.0",
        formats="OpenUSD, MDL, JSON",
        notes=(
            "Hugging Face dataset (~55 MB main tree): 56 FANUC robot SimReady "
            "USD packages with materials/metadata; simulation assets, not CAD/STEP"
        ),
    ),
    BulkSource(
        name="franka-simready",
        title="Franka Robotics SimReady Assets",
        category="robotics",
        kind="git_clone",
        url="https://huggingface.co/datasets/frankarobotics/simready-assets",
        license="CC BY 4.0 (attribution required)",
        formats="OpenUSD/USDA",
        notes=(
            "Hugging Face dataset (~151 MB main tree): Franka robot SimReady "
            "USD/USDA packages; simulation assets, not CAD/STEP"
        ),
    ),
    BulkSource(
        name="simready-assets",
        title="NVIDIA SimReady Assets",
        category="robotics",
        kind="external",
        url="https://huggingface.co/datasets/nvidia/simready-assets",
        license=(
            "CC-BY-4.0 dataset card / per-package LICENSE.txt (attribution + "
            "modified notice required)"
        ),
        formats="OpenUSD/USDA, MDL, PNG/textures, JSON (SimReady packages)",
        notes=(
            "External selective HF fetch ONLY — NEVER git_clone: ~506 GB main "
            "snapshot, 3,285 assets, 100k+ files; per-package "
            "com.nvidia.simready.packaging.json + .metadata/LICENSE.txt are "
            "authoritative (forum thread did not explicitly confirm modified "
            "commercial redistribution); use hf download --include per package; "
            "simulation USD, not STEP/print-ready"
        ),
    ),
    BulkSource(
        name="simready-warehouse-01",
        title="NVIDIA SimReady Warehouse 01",
        category="robotics",
        kind="external",
        url="https://huggingface.co/datasets/nvidia/PhysicalAI-SimReady-Warehouse-01",
        license="CC BY 4.0 (attribution required)",
        formats="OpenUSD/USDA, MDL, PNG previews, CSV catalog",
        notes=(
            "External/manual large HF source (~14.45 GB main tree, ~13,640 files): "
            "753 warehouse assets/scenes; could be cloned but prefer selective "
            "hf download; simulation USD, not CAD/STEP"
        ),
    ),
    BulkSource(
        name="isaacsim-assets",
        title="NVIDIA Isaac Sim Robot Assets",
        category="robotics",
        kind="external",
        url="https://huggingface.co/datasets/nvidia/isaacsim-assets",
        license=(
            "Mixed per-package licenses (CC-BY-4.0 / BSD-3-Clause / Apache-2.0; "
            "some unknown) — verify .metadata/license.txt before use"
        ),
        formats="OpenUSD/USDA, MDL, JSON, PNG",
        notes=(
            "External hold: HF dataset (~2.03 GB main tree, 137 robot packages) "
            "has no dataset-level license tag; per-package .metadata/license.txt "
            "and packaging JSON govern; audit all packages before bulk fetch; "
            "Isaac Sim bundled library is NOT redistributable"
        ),
    ),
    BulkSource(
        name="usdcraft-10k",
        title="USDCraft-10K (SimReady OpenUSD)",
        category="robotics",
        kind="external",
        url="https://huggingface.co/datasets/nvidia/USDCraft-10K",
        license="Apache-2.0",
        formats="OpenUSD .usdc, JSON metadata, PNG thumbnails",
        notes=(
            "External selective HF fetch: ~28.88 GB main tree (usedStorage "
            "~55.7 GB), 10,000 objects (8,223 articulated + 1,777 rigid), "
            "physics metadata/joints/collision/mass; code github.com/NVlabs/USDCraft; "
            "prefer hf download over git_clone; not STEP/CAD"
        ),
    ),
    BulkSource(
        name="usdcraft-daily-10k",
        title="USDCraft-Daily-10K (deformable OpenUSD)",
        category="robotics",
        kind="external",
        url="https://huggingface.co/datasets/nvidia/USDCraft-Daily-10K",
        license="Apache-2.0",
        formats="OpenUSD .usdc, JSON metadata, PNG thumbnails",
        notes=(
            "External selective HF fetch: ~26.92 GB main tree, 10,000 deformable/"
            "soft objects across 2,500 categories (cloth, soft volumes, rods, "
            "hybrids); arXiv 2612.03411; prefer hf download over git_clone; "
            "not STEP/CAD"
        ),
    ),
    # ------------------------------------------------------------------
    # Research / public datasets
    # ------------------------------------------------------------------
    _gh(
        "nasa-3d-resources",
        "NASA 3D Resources",
        "research",
        "nasa/NASA-3D-Resources",
        "master",
        "Generally no US copyright; no endorsement/logos; exclude third-party items",
        "STL, GLB, FBX, BLEND",
        "~5 GB; 342 STL + 257 GLB; spacecraft/rockets",
    ),
    BulkSource(
        name="smithsonian-3d",
        title="Smithsonian Open Access 3D",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/hugging-3d/smithsonian-open-access-3d",
        license="CC0",
        formats="GLB",
        notes="Hugging Face mirror (3d.si.edu): 3,451 GLB (~22 GB); low mechanical relevance",
    ),
    BulkSource(
        name="nih-3d",
        title="NIH 3D",
        category="research",
        kind="external",
        url="https://3d.nih.gov",
        license="Per-entry license; medical/ethics caveats",
        formats="STL, OBJ, GLB, STEP",
        notes="External/manual source: biomedical/scientific models; per-entry license",
    ),
    BulkSource(
        name="google-scanned-objects",
        title="Google Scanned Objects",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/hugging-3d/google-scanned-objects",
        license="CC-BY 4.0",
        formats="SDF, OBJ, GLB",
        notes="Hugging Face mirror: 1,030 household scans; scans, not CAD",
    ),
    _gh(
        "ikea-3d-assembly",
        "IKEA 3D Assembly Dataset",
        "research",
        "IKEA/IKEA3DAssemblyDataset",
        "main",
        "CC BY-NC-SA 4.0 (non-commercial; share-alike)",
        "GLB, OBJ, PDF manuals",
        "Plain Git (~146 MB): 5 furniture products (LACK, EKET x2, BEKVAM, "
        "DALFRED) with GLB (meters, materials), OBJ (mm, base color) and "
        "assembly PDFs; non-commercial/share-alike",
    ),
    BulkSource(
        name="omniobject3d",
        title="OmniObject3D (3D objects repack)",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/hugging-3d/omniobject3d-3d-objects",
        license="CC BY 4.0 (attribution required)",
        formats="GLB (untextured scans), PNG, JSON",
        notes=(
            "External/manual large HF source (~27.19 GB main tree): 6,000 scanned "
            "objects / 190 categories, 9,090 untextured GLB + renders/JSON; "
            "official full raw ~1.2 TB via OpenXLab; scans, not CAD/STEP"
        ),
    ),
    BulkSource(
        name="abo-3d-objects",
        title="Amazon Berkeley Objects (ABO 3D)",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/hugging-3d/abo-3d-objects",
        license="CC BY 4.0 (attribution to Amazon required)",
        formats="GLB/glTF PBR models, renders, parquet",
        notes=(
            "External selective HF fetch: ~203 GB repack main tree; official "
            "abo-3dmodels.tar is 154 GB (7,953 products, glTF/GLB PBR); license "
            "changed CC BY-NC -> CC BY 4.0 in 2023 (older papers may say NC); "
            "not CAD/STEP"
        ),
    ),
    _gh(
        "thingi10k",
        "Thingi10K",
        "research",
        "Thingi10K/Thingi10K",
        "main",
        "Per-model licenses; poor geometry quality",
        "STL meshes",
        "10K Thingiverse meshes",
    ),
    BulkSource(
        name="cadgenbench",
        title="CADGenBench",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/HuggingAI4Engineering/cadgenbench-data",
        license="ODC-BY 1.0",
        formats=".STEP, .PNG, .YAML, .NPZ",
        notes=(
            "Hugging Face dataset: 81 mechanical-part benchmark fixtures "
            "(49 generation from engineering drawings, 32 editing from starting STEP), "
            "~199 MB; public task inputs only, ground truth withheld (private)"
        ),
    ),
    BulkSource(
        name="objaverse",
        title="Objaverse",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/allenai/objaverse",
        license="ODC-By + per-object CC/NC",
        formats="GLB meshes",
        notes="Hugging Face dataset: 800K+ annotated meshes (~8.9 TB); mostly decorative/scanned",
    ),
    BulkSource(
        name="abc-dataset",
        title="ABC Dataset",
        category="research",
        kind="external",
        url="https://deep-geometry.github.io/abc-dataset",
        license=(
            "No explicit open license; copyright creators; Onshape Terms of Use 1.g.ii; "
            "commercial use unclear"
        ),
        formats="STEP, Parasolid, STL, OBJ, meta/features (7z chunks)",
        notes=(
            "External/manual source: 1M CAD models; copyright owned by creators under "
            "Onshape Terms of Use 1.g.ii; data hosted as 7z chunks on archive.nyu.edu "
            "via data/*_v00.txt (GitHub repo is the gh-pages site only)"
        ),
    ),
    BulkSource(
        name="deepcad",
        title="DeepCAD Dataset",
        category="research",
        kind="external",
        url="https://www.cs.columbia.edu/cg/deepcad/data.tar",
        license="Code MIT; data parsed from Onshape public docs/ABC (Onshape Terms; research use)",
        formats="JSON CAD construction sequences, HDF5 (.h5) vectors; STEP/PLY via scripts",
        notes=(
            "External/manual source: 178,238 CAD models/construction sequences; "
            "~208 MB gzipped tar (cad_json.tar.gz, cad_vec.tar.gz, split JSON); "
            "Google Drive backup; repo github.com/ChrisWu1997/DeepCAD (MIT code)"
        ),
    ),
    BulkSource(
        name="fusion360-gallery",
        title="Fusion 360 Gallery",
        category="research",
        kind="external",
        url="https://github.com/AutodeskAILab/Fusion360GalleryDataset",
        license=(
            "Autodesk non-commercial research license (research only; no full redistribution)"
        ),
        formats="STEP, SMT, OBJ, JSON (7z/zip archives)",
        notes=(
            "External/manual source: GitHub repo is docs/tools only; S3 archives: "
            "reconstruction 8,625 sequences (~2.0 GB), segmentation 35,680 parts (~3.1 GB), "
            "assembly 8,251 assemblies / 154,468 parts (~18.8 GB, 11x 7z via script)"
        ),
    ),
    BulkSource(
        name="cad-1000-hours",
        title="CAD-1K Open v2 (CAD-1000-hours)",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/markov-ai/cad-1000-hours",
        license="CC BY-NC 4.0 (non-commercial)",
        formats=(
            "DWG, SLDPRT/SLDASM/SLDDRW, RVT, SKP, CATPart/CATProduct, NX PRT, "
            "PDF, MP4 recordings, JSON/scripts"
        ),
        notes=(
            "Hugging Face public, ungated dataset: 509 Windows CAD task recordings "
            "(1,018 hours) across AutoCAD, SOLIDWORKS, Revit, SketchUp, CATIA, NX, "
            "V-Ray; ~442 GB HF usedStorage (~412 GiB, 5,455 files, individual clip.mp4 "
            "up to ~3.4 GB); non-commercial license; git_clone pulls hundreds of GB — "
            "use selective HF download"
        ),
    ),
    BulkSource(
        name="mfcad-plus-plus",
        title="MFCAD++",
        category="research",
        kind="external",
        url=(
            "https://pure.qub.ac.uk/en/datasets/"
            "mfcad-dataset-dataset-for-paper-hierarchical-cadnet-learning-from"
        ),
        license="CC BY 4.0",
        formats="STEP (ZIP); HDF5 B-rep graphs",
        notes=(
            "External/manual source: QUB Pure portal (DOI "
            "10.17034/d1fec5a0-8c10-4630-b02e-b92dc81df823); 59,665 STEP "
            "solids (~1.54 GB), 25 face-level machining-feature classes, "
            "41,766/8,950/8,949 train/val/test split"
        ),
    ),
    BulkSource(
        name="shapenet",
        title="ShapeNet",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/ShapeNet/ShapeNetCore",
        license="Non-commercial research/education only (ShapeNet Terms)",
        formats="Meshes (ShapeNetCore v2: 55 categories, ~51,300 models)",
        notes=(
            "External/manual gated HF: ShapeNetCore v2 requires full name, PI/advisor, "
            "affiliation, purpose, country + non-commercial-use-only checkbox; ShapeNet "
            "Terms limit use to non-commercial research/education; separate gated "
            "ShapeNetSem-archive available"
        ),
    ),
    BulkSource(
        name="cad-recode",
        title="CAD-Recode v1.5",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/filapro/cad-recode-v1.5",
        license="CC BY-NC 4.0 (non-commercial research only)",
        formats="CadQuery Python scripts (.py)",
        notes=(
            "ICCV 2025; Hugging Face dataset (filapro/cad-recode-v1.5): ~1M procedural "
            "CAD sequences as CadQuery Python (~991K train in 100 batches + 982 val); "
            "public/ungated; ~1M-file clone, filter or use HF snapshot download for "
            "subsets; code at github.com/filaPro/cad-recode"
        ),
    ),
    BulkSource(
        name="zero-to-cad",
        title="Zero-to-CAD 1M",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/ADSKAILab/Zero-To-CAD-1m",
        license="Apache-2.0",
        formats="Parquet (CadQuery .py, STEP, STL, 8 PNG renders)",
        notes=(
            "Hugging Face dataset (Autodesk AI Lab): 999,633 synthetic executable "
            "CadQuery sequences, ungated, ~349 GB (incl. DINOv3/FAISS embeddings); "
            "clone downloads all LFS shards; prefer zero-to-cad-100k for a subset"
        ),
    ),
    BulkSource(
        name="zero-to-cad-100k",
        title="Zero-to-CAD 100K",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/ADSKAILab/Zero-To-CAD-100k",
        license="Apache-2.0",
        formats="Parquet (CadQuery .py, STEP, STL, 8 PNG renders)",
        notes=(
            "Hugging Face curated geometrically diverse subset of Zero-to-CAD 1M: "
            "~100K sequences, ungated, ~28.3 GB across 210 parquet shards; "
            "git_clone pulls all LFS shards — selective HF download safer"
        ),
    ),
    BulkSource(
        name="text2cad",
        title="Text2CAD",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/SadilKhan/Text2CAD",
        license="CC BY-NC-SA 4.0 (non-commercial; gated acceptance required)",
        formats="CAD command sequences (JSON, .csv, .pkl vectors) + text annotations/images; .pth checkpoint",
        notes=(
            "NeurIPS 2024 Spotlight; ~170K DeepCAD-derived models / ~660K text prompts; "
            "HF gated (auto-approve after login + non-commercial agreement); ~605 GB total "
            "(v1.0 147 GB, v1.1 458 GB); use `hf download` with a Hugging Face token; "
            "code at github.com/SadilKhan/Text2CAD"
        ),
    ),
    BulkSource(
        name="omni-cad",
        title="Omni-CAD (CAD-MLLM)",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/jingwei-xu-00/Omni-CAD",
        license="MIT",
        formats="CAD command JSON + text captions (Omni-CAD.zip); STEP/point clouds/images via preprocessing",
        notes=(
            "CAD-MLLM multimodal dataset: ~450K instances, ~1.24 GB ungated HF repo; "
            "clone needs git-lfs for Omni-CAD.zip; code at github.com/CAD-MLLM/CAD-MLLM; "
            "HF card declares MIT, but preprocessing is based on DeepCAD (Onshape-derived) "
            "— verify upstream provenance before commercial use"
        ),
    ),
    BulkSource(
        name="benchcad",
        title="BenchCAD",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/BenchCAD/BenchCAD",
        license="CC BY 4.0",
        formats="Parquet (CadQuery .py + PNG renders)",
        notes=(
            "Hugging Face dataset (~1 GB, ungated): 17,900 synthetic CadQuery samples "
            "across 106 mechanical part families, each with GT CadQuery .py + 5 PNG "
            "renders; plus held-out edit-bench and QA benchmark; datasets configs "
            "code_gen, edit-bench, QA"
        ),
    ),
    BulkSource(
        name="cadengbench",
        title="CADEngBench",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/cadengbench/CADEngBench",
        license="CC BY 4.0",
        formats="JSONL prompts/tasks, CadQuery/STEP part files, FEA/eval data",
        notes=(
            "Hugging Face dataset (~284 MB, ungated): 159 BenchCAD-derived "
            "CADEngBench-P parts and 600 generation/editing tasks across P/A; "
            "DO NOT TRAIN — contains evaluation labels and canary; gated non-commercial "
            "companion is cadengbench-fusion; code github.com/coderjs-lab/cadengbench (MIT)"
        ),
    ),
    BulkSource(
        name="muse",
        title="MUSE",
        category="research",
        kind="git_clone",
        url="https://huggingface.co/datasets/dongxiaoyu/MUSE",
        license="CC BY 4.0",
        formats="JSONL metadata + images (4-view dimensioned drawings, 3D STP renders)",
        notes=(
            "Hugging Face dataset (~22 MB, ungated): 106 CAD design cases with "
            "rubric-style evaluation, metadata.jsonl + images; benchmark only — "
            "no CAD source files"
        ),
    ),
    BulkSource(
        name="mfcad-vlm",
        title="MFCAD-VLM (VLM-CAD feature recognition)",
        category="research",
        kind="external",
        url="https://zenodo.org/records/14038050",
        license="CC BY 4.0",
        formats="STEP, JSON feature annotations, PNG multi-view images",
        notes=(
            "External/manual source: Zenodo record 14038050 (DOI 10.5281/zenodo.14038050), "
            "~330 MB; 101 STEP cases with expert feature Ground Truth JSON "
            "(easy/medium/hard) + 402 isometric PNG renders; direct Zenodo file download "
            "returns 403 to curl — use browser; code "
            "github.com/Davidlequnchen/VLM-CADFeatureRecognition (MIT)"
        ),
    ),
    BulkSource(
        name="sketchgraphs",
        title="SketchGraphs",
        category="research",
        kind="external",
        url="https://sketchgraphs.cs.princeton.edu/",
        license=(
            "Code MIT; data copyright Onshape creators; Onshape Terms of Use 1.g.ii "
            "(research; commercial unclear)"
        ),
        formats="JSON sketch graphs (~43 GB tar shards), construction-sequence .npy (~15 GB)",
        notes=(
            "External/manual source: 15M CAD sketches as geometric constraint graphs; "
            "direct Princeton HTTPS: sequence/sg_all.npy (~15 GB) + filtered "
            "train/val/test .npy, raw ~43 GB zstd tar shards at /shards; code "
            "github.com/PrincetonLIPS/sketchgraphs (MIT); unofficial HF mirrors "
            "lack license — do not use"
        ),
    ),
    BulkSource(
        name="tmcad",
        title="TMCAD v2",
        category="research",
        kind="external",
        url="https://github.com/Qiang-Zou/BRT/blob/main/DATASET.md",
        license="GPL-3.0 (copyleft — note for redistribution)",
        formats="STEP (.stp)",
        notes=(
            "External/manual source: v2 (2025-11-02) 9,799 STEP models in 10 mechanical "
            "categories (bearing, bolt-screw, bracket, flange, gear, nut, shaft, coupling, "
            "pulley, spring); download via manual ZJU pan link in DATASET.md"
        ),
    ),
    BulkSource(
        name="automate",
        title="AutoMate assembly/mating dataset",
        category="research",
        kind="external",
        url="https://zenodo.org/records/7776208",
        license="CC0 1.0 (Zenodo source record)",
        formats="STEP, Parasolid, JSON assembly hierarchy, Apache Parquet metadata",
        notes=(
            "External/manual source: Zenodo 7776208 (DOI 10.5061/dryad.2547d7wvw; code "
            "Zenodo 7750955 MIT); files: step.zip 13.2 GB, parasolid.zip 20.5 GB, "
            "assemblies.zip 911 MB, parquet metadata ~317 MB; ~255K assemblies / ~452K "
            "parts / ~1.29M mates; Onshape-origin; HF parquet-only mirror "
            "Zenodo-ML/AutoMate-CAD-Assembly-Mating-Dataset (~271 MB) says license "
            "'other' — discrepancy vs CC0 source record; Zenodo may 403 to curl, "
            "browser works"
        ),
    ),
    BulkSource(
        name="cadquarry",
        title="CadQuarry",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/jacobjennings/cadquarry",
        license="Data CC0-1.0; code Apache-2.0",
        formats="JSONL + Parquet (CadQuery .py, metadata/params); optional STEP/STL/PNG",
        notes=(
            "External selective HF download ONLY — NEVER git_clone; ungated repo ~3.1 TB "
            "total; configs 1k 4.75 GB, 2k 9.7 GB, 5k 23.7 GB, 10k 46.7 GB, 20k 90.5 GB, "
            "50k 218.8 GB, 100k 431.6 GB with -renders/-stl/-step/-geo/-full variants; "
            "use hf download --include or load_dataset; execution-validated procedural "
            "CadQuery for mechanical part families; generator "
            "github.com/jacobjennings/CadQuarry (Apache-2.0)"
        ),
    ),
    BulkSource(
        name="objaverse-xl",
        title="Objaverse-XL",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/allenai/objaverse-xl",
        license="ODC-BY 1.0; per-object licenses vary (check each)",
        formats="GLB/mesh objects via downloader (metadata + assets)",
        notes=(
            "External/manual downloader (github.com/allenai/objaverse-xl): HF repo "
            "~4.5 GB is metadata/downloader assets only; 10M+ objects fetched from "
            "original sources (multi-TB total); not CAD B-rep, mostly decorative/scanned; "
            "Polycam subset academic non-commercial request-gated"
        ),
    ),
    BulkSource(
        name="partnet",
        title="PartNet",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/ShapeNet/PartNet-archive",
        license="Non-commercial research/education only (ShapeNet Terms)",
        formats="Meshes, point clouds, part annotations (ZIP chunks, HDF5)",
        notes=(
            "External/manual gated HF: requires full name, PI, affiliation, purpose, "
            "country + non-commercial-use-only checkbox; archives data_v0_chunk.zip "
            "302 MB + .z01-.z10 (10 GB each), sem_seg_h5.zip 8 GB, ins_seg_h5.zip 20 GB; "
            "derived from ShapeNet"
        ),
    ),
    BulkSource(
        name="partnet-mobility",
        title="PartNet-Mobility (SAPIEN)",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/sapien-sim/PartNetMobility",
        license="Non-commercial research/education only (ShapeNet terms)",
        formats="URDF/articulated objects + meshes, motion annotations/materials",
        notes=(
            "External/manual gated HF: institutional-email verification strongly "
            "encouraged (generic emails may be rejected); ~2,346 articulated objects "
            "(2K) for the SAPIEN simulator; non-commercial research/education only; "
            "builds on ShapeNet terms"
        ),
    ),
    BulkSource(
        name="gapartnet",
        title="GAPartNet",
        category="research",
        kind="external",
        url="https://github.com/PKU-EPIC/GAPartNet",
        license="CC BY-NC 4.0 (non-commercial)",
        formats="Object/part assets, annotations, rendered point clouds",
        notes=(
            "External/manual gated: access via Google Form + Terms (README on release "
            "branch; no repo LICENSE file); derived from PartNet-Mobility; checkpoints/"
            "assets on Google Drive; official HF jirufengyu/gapartnet holds split IDs "
            "only and is mis-tagged openrail — ignore"
        ),
    ),
    BulkSource(
        name="cadengbench-fusion",
        title="CADEngBench-Fusion",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/cadengbench/CADEngBench-Fusion",
        license="Non-commercial research only (Fusion 360 Gallery-derived; gated)",
        formats="Fusion 360 Gallery-derived parts + assembly body pairs",
        notes=(
            "External/manual gated HF: non-commercial research; companion to "
            "cadengbench; 141 Fusion 360 Gallery-derived parts + all 150 "
            "CADEngBench-A assembly body pairs"
        ),
    ),
    BulkSource(
        name="modelnet",
        title="ModelNet",
        category="research",
        kind="external",
        url="https://modelnet.cs.princeton.edu/",
        license="Academic research only; no explicit open license",
        formats="OFF polygon meshes",
        notes=(
            "External/manual source: ModelNet10/40/full; 127,915 CAD models / 662 "
            "categories (ModelNet40: 12,311 models / 40 classes); site states academic "
            "research only; no public repo"
        ),
    ),
    BulkSource(
        name="img2cad",
        title="Img2CAD dataset",
        category="research",
        kind="external",
        url="https://huggingface.co/datasets/qq456cvb/img2cad-dataset",
        license="Declared MIT; provenance caveat: PartNet/ShapeNet non-commercial terms",
        formats="H5 CAD-command format, OBJ, Blender renders, splits",
        notes=(
            "External hold/legal review: ungated HF ~613 MB, 4,574 models (chair 1,026, "
            "table 3,243, storage furniture 305); README says splits follow PartNet and "
            "data is annotated CAD from PartNet-derived furniture (ShapeNet/PartNet "
            "non-commercial terms); code github.com/qq456cvb/Img2CAD (MIT), "
            "SIGGRAPH Asia 2025"
        ),
    ),
)

BULK_SOURCE_MAP: dict[str, BulkSource] = {source.name: source for source in BULK_SOURCES}


def list_sources(category: str | None = None) -> list[BulkSource]:
    """Return catalog sources, optionally filtered by category."""
    if category is None:
        return list(BULK_SOURCES)
    return [source for source in BULK_SOURCES if source.category == category]


def get_source(name: str) -> BulkSource:
    """Look up a catalog source by name."""
    try:
        return BULK_SOURCE_MAP[name]
    except KeyError:
        available = ", ".join(source.name for source in BULK_SOURCES)
        raise ValueError(f"Unknown bulk source {name!r}. Available sources: {available}") from None


def _repos_for(source: BulkSource) -> tuple[tuple[str, str], ...]:
    """Return (repo_path, ref) pairs, parsing the URL when repos is empty."""
    if source.repos:
        return source.repos

    parsed = urllib.parse.urlparse(source.url)
    host = parsed.netloc.lower()
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if parts and parts[-1].endswith(".git"):
        parts[-1] = parts[-1][:-4]
    if host.endswith("github.com") and len(parts) >= 2:
        return ((f"{parts[0]}/{parts[1]}", "main"),)
    if host.endswith("gitlab.com") and parts:
        return (("/".join(parts), "main"),)
    return ()


def plan_fetch(source: BulkSource) -> list[str]:
    """Return downloadable URLs or git clone commands for dry-run output."""
    if source.kind == "github_zip":
        return [
            f"https://codeload.github.com/{repo}/zip/refs/heads/{ref}"
            for repo, ref in _repos_for(source)
        ]
    if source.kind == "gitlab_zip":
        commands: list[str] = []
        for repo, ref in _repos_for(source):
            repo_name = repo.rsplit("/", 1)[-1]
            commands.append(f"https://gitlab.com/{repo}/-/archive/{ref}/{repo_name}-{ref}.zip")
        return commands
    if source.kind == "page_zip":
        return [source.url]
    if source.kind == "git_clone":
        return [f"git clone --depth 1 {source.url}"]
    if source.kind == "external":
        return []
    raise RuntimeError(f"Unknown bulk source kind {source.kind!r} for {source.name!r}")


async def _fetch_text(client: HTTPClient, url: str) -> str:
    """Fetch a text/HTML document using an existing HTTPClient."""
    response = await client._client.get(url)
    response.raise_for_status()
    return response.text


def _validate_zip_members(zf: zipfile.ZipFile, target_dir: Path) -> None:
    """Reject absolute paths, traversal components, and paths escaping target_dir."""
    root = target_dir.resolve()
    for info in zf.infolist():
        name = info.filename
        if not name or name.startswith(("/", "\\")) or "\\" in name:
            raise ValueError(f"Unsafe ZIP member path: {name!r}")
        posix = PurePosixPath(name)
        if any(part == ".." for part in posix.parts):
            raise ValueError(f"Unsafe ZIP member path: {name!r}")
        resolved = (root / posix).resolve()
        if not resolved.is_relative_to(root):
            raise ValueError(f"Unsafe ZIP member path: {name!r}")


def _strip_prefix(members: list[PurePosixPath]) -> str | None:
    """Return a common top-level directory to strip, or None."""
    if not members:
        return None
    first_parts = {member.parts[0] for member in members if member.parts}
    if len(first_parts) != 1:
        return None
    if any(len(member.parts) < 2 for member in members):
        return None
    return next(iter(first_parts))


def _extract_zip(
    zip_path: Path,
    target_dir: Path,
    include: tuple[str, ...] | None,
) -> Path:
    """Safely extract a ZIP into target_dir, optionally filtering relative paths."""
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        _validate_zip_members(zf, target_dir)
        files = [PurePosixPath(info.filename) for info in zf.infolist() if not info.is_dir()]
        prefix = _strip_prefix(files)
        for info in zf.infolist():
            if info.is_dir():
                continue
            posix = PurePosixPath(info.filename)
            if prefix is not None:
                posix = PurePosixPath(*posix.parts[1:])
            rel = posix.as_posix()
            if include and not any(fnmatch.fnmatch(rel, pattern) for pattern in include):
                continue
            out_path = target_dir / Path(*posix.parts)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, out_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    return target_dir


def _remove_path(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


async def _download_and_extract(
    client: HTTPClient,
    url: str,
    target_dir: Path,
    *,
    include: tuple[str, ...] | None,
) -> Path:
    """Download a ZIP from url and extract it into target_dir."""
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = target_dir.parent / f".{target_dir.name}.download.zip"
    try:
        await client.download_file(url, tmp_zip)
        return _extract_zip(tmp_zip, target_dir, include)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink()


async def _fetch_zip_repos(
    source: BulkSource,
    root: Path,
    *,
    force: bool,
    include: tuple[str, ...] | None,
) -> list[Path]:
    repos = _repos_for(source)
    if not repos:
        raise RuntimeError(f"No repository information for bulk source {source.name!r}")
    results: list[Path] = []
    async with HTTPClient(timeout=120.0) as client:
        for repo, ref in repos:
            repo_name = repo.rsplit("/", 1)[-1]
            target = root / repo_name
            if target.exists() and not force:
                logger.info("Skipping existing %s", target)
                results.append(target)
                continue
            if force:
                _remove_path(target)
            root.mkdir(parents=True, exist_ok=True)
            if source.kind == "github_zip":
                url = f"https://codeload.github.com/{repo}/zip/refs/heads/{ref}"
            else:
                url = f"https://gitlab.com/{repo}/-/archive/{ref}/{repo_name}-{ref}.zip"
            logger.info("Fetching %s", url)
            results.append(await _download_and_extract(client, url, target, include=include))
    return results


async def _fetch_page_zip(
    source: BulkSource,
    root: Path,
    *,
    force: bool,
    include: tuple[str, ...] | None,
) -> list[Path]:
    if root.exists() and not force:
        logger.info("Skipping existing %s", root)
        return [root]
    if force:
        _remove_path(root)
    root.mkdir(parents=True, exist_ok=True)
    async with HTTPClient(timeout=120.0) as client:
        page = await _fetch_text(client, source.url)
        match = _ZIP_HREF_RE.search(page)
        if not match:
            raise RuntimeError(f"No .zip link found on page {source.url}")
        href = html.unescape(match.group(1))
        zip_url = urllib.parse.urljoin(source.url, href)
        logger.info("Fetching page ZIP %s", zip_url)
        downloaded = await client.download_file(zip_url, root / ".page.download.zip")
        try:
            return [_extract_zip(downloaded, root, include)]
        finally:
            if downloaded.exists():
                downloaded.unlink()


async def _fetch_git_clone(source: BulkSource, root: Path, *, force: bool) -> list[Path]:
    slug = source.url.rstrip("/").rsplit("/", 1)[-1]
    if slug.endswith(".git"):
        slug = slug[:-4]
    target = root / slug
    if target.exists() and not force:
        logger.info("Skipping existing %s", target)
        return [target]
    if force:
        _remove_path(target)
    root.mkdir(parents=True, exist_ok=True)
    logger.info("Cloning %s into %s", source.url, target)
    proc = await asyncio.create_subprocess_exec(
        "git",
        "clone",
        "--depth",
        "1",
        source.url,
        str(target),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        detail = stderr.decode(errors="replace").strip()
        raise RuntimeError(f"git clone failed for {source.name!r}: {detail}")
    return [target]


async def fetch_source(
    name: str,
    dest: Path,
    *,
    dry_run: bool = False,
    force: bool = False,
    include: tuple[str, ...] | None = None,
) -> list[Path]:
    """Fetch one bulk source into dest/source.name/ and return created paths."""
    source = get_source(name)
    if dry_run:
        return []
    if source.kind == "external":
        raise RuntimeError(
            f"Bulk source {source.name!r} is manual/external and cannot be fetched "
            f"automatically. See {source.url} — {source.notes}"
        )

    dest = Path(dest)
    root = dest / source.name
    if source.kind in ("github_zip", "gitlab_zip"):
        return await _fetch_zip_repos(source, root, force=force, include=include)
    if source.kind == "page_zip":
        return await _fetch_page_zip(source, root, force=force, include=include)
    if source.kind == "git_clone":
        return await _fetch_git_clone(source, root, force=force)
    raise RuntimeError(f"Unknown bulk source kind {source.kind!r} for {source.name!r}")
