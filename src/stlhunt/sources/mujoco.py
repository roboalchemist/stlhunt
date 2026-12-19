"""MuJoCo Menagerie source — GitHub-hosted robot MJCF and STL/OBJ models.

Google DeepMind's `mujoco_menagerie` repository publishes simulation-ready
robot models: MJCF (``.xml``) definitions alongside STL/OBJ meshes (and
occasional PLY/3MF/STEP files), plus textures (``.png``) in per-robot
directories.  No authentication is required; the full file tree is fetched
once from the GitHub Trees API and cached for 24 hours by
:class:`~stlhunt.sources.openrepo.OpenRepoSource`.
"""

from __future__ import annotations

from stlhunt.models import SourceName
from stlhunt.sources.openrepo import OpenRepoSource


class MuJoCoMenagerieSource(OpenRepoSource):
    """MuJoCo Menagerie robot model repository adapter."""

    name = SourceName.MUJOCO
    repo = "google-deepmind/mujoco_menagerie"
    branch = "main"
    creator = "Google DeepMind"
    license = "Per-model licenses (check model directory)"

    model_exts = frozenset({".stl", ".obj", ".ply", ".3mf", ".step", ".stp"})
    all_exts = frozenset({".stl", ".obj", ".ply", ".3mf", ".step", ".stp", ".xml", ".urdf", ".png"})
