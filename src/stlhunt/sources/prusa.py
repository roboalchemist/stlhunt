"""Prusa i3 source — GitHub-hosted Original Prusa i3 printer parts.

Provides STL, SCAD, STEP, DXF, 3MF, OBJ, and PLY model files from the
``prusa3d/Original-Prusa-i3`` repository (``MK3S`` branch), including spare
printer parts, extruder assemblies, and printable upgrades.

Files are downloaded directly from raw.githubusercontent.com (no auth).  The
full file tree is fetched from the GitHub Trees API and cached in memory for
24 hours by the shared :class:`~stlhunt.sources.openrepo.OpenRepoSource` base.
"""

from __future__ import annotations

from stlhunt.models import SourceName
from stlhunt.sources.openrepo import OpenRepoSource


class PrusaSource(OpenRepoSource):
    """Source adapter for Original Prusa i3 printer parts on GitHub.

    Exposes STL, step/stp, SCAD, DXF, 3MF, OBJ, and PLY files from the
    ``prusa3d/Original-Prusa-i3`` repository's ``MK3S`` branch.
    """

    name = SourceName.PRUSA
    repo = "prusa3d/Original-Prusa-i3"
    branch = "MK3S"
    creator = "Prusa Research"
    license = "GPL-2.0"

    model_exts = frozenset({".stl", ".step", ".stp", ".scad", ".dxf", ".3mf", ".obj", ".ply"})
    all_exts = frozenset({".stl", ".step", ".stp", ".scad", ".dxf", ".3mf", ".obj", ".ply"})
