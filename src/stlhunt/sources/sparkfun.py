"""SparkFun 3D_Models source — GitHub-hosted board and product models.

The `sparkfun/3D_Models <https://github.com/sparkfun/3D_Models>`_ repository
publishes mechanical models for SparkFun boards, enclosures, and products,
typically provided as STEP, IGES, and STL files alongside PDF drawings.  All
files are downloaded directly from raw.githubusercontent.com (no auth, public
repository) and the full file tree is fetched once from the GitHub Trees API
and cached for 24 hours.
"""

from __future__ import annotations

from stlhunt.models import SourceName
from stlhunt.sources.openrepo import OpenRepoSource


class SparkFunSource(OpenRepoSource):
    """SparkFun 3D_Models repository source adapter."""

    name = SourceName.SPARKFUN
    repo = "sparkfun/3D_Models"
    branch = "master"
    creator = "SparkFun Electronics"
    license = "CC-BY-SA 4.0"

    #: Searchable / downloadable model extensions.
    model_exts = frozenset({".stl", ".step", ".stp", ".iges", ".igs", ".obj", ".3mf", ".ply"})
    #: Related files returned by get() (model files plus datasheet PDFs).
    all_exts = frozenset(
        {
            ".stl",
            ".step",
            ".stp",
            ".iges",
            ".igs",
            ".obj",
            ".3mf",
            ".ply",
            ".pdf",
        }
    )
