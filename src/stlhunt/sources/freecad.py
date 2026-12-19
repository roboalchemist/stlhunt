"""FreeCAD-library source — GitHub-hosted, no auth required.

The official FreeCAD parts library (``FreeCAD/FreeCAD-library``) contains
~8,700 CAD parts and assemblies, published as FreeCAD documents (``.FCStd``),
STEP files (``.step``/``.stp``), and printable meshes (``.stl``, ``.obj``,
``.3mf``, ``.ply``), along with IGES exports in some directories.

Files are downloaded directly from raw.githubusercontent.com (no auth). The
full file tree is fetched once from the GitHub Trees API and cached in memory
for 24 hours via :class:`~stlhunt.sources.openrepo.OpenRepoSource`.
"""

from __future__ import annotations

from stlhunt.models import SourceName
from stlhunt.sources.openrepo import OpenRepoSource


class FreeCADLibrarySource(OpenRepoSource):
    """FreeCAD parts library source adapter.

    Delegates tree fetching, caching, search, and detail building to
    :class:`OpenRepoSource`.
    """

    name = SourceName.FREECAD
    repo = "FreeCAD/FreeCAD-library"
    branch = "master"
    creator = "FreeCAD community"
    license = "CC-BY-3.0 assets; LGPL-2.1+ code"

    model_exts = frozenset({".stl", ".step", ".stp", ".fcstd", ".obj", ".3mf", ".ply"})
    all_exts = frozenset(
        {".stl", ".step", ".stp", ".fcstd", ".obj", ".3mf", ".ply", ".iges", ".igs"}
    )
