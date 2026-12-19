"""Generic base class for open, GitHub-hosted 3D model repositories.

Many public libraries (FreeCAD-library, SparkFun 3D_Models, Prusa i3, MuJoCo
Menagerie, ...) publish their model files in a public GitHub repository.  This
base class fetches the full repository tree once through the GitHub Trees API
(cached 24 hours, per concrete subclass), filters blob paths by extension for
:meth:`~OpenRepoSource.search`, and groups sibling files into a
:class:`~stlhunt.models.ModelDetail` for :meth:`~OpenRepoSource.get`.

Subclasses only need to set the class attributes (``name``, ``repo``,
``branch``, ``creator``, ``license``, and optionally ``model_exts`` /
``all_exts``).
"""

from __future__ import annotations

import logging
import time
import urllib.parse

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

_GITHUB_HEADERS = {
    "Accept": "application/vnd.github.v3+json",
}

_FMT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}

# Module-level cache keyed by (concrete subclass, tree URL) so subclasses never
# share entries and each subclass's cache survives across instances.
_TREE_CACHES: dict[tuple[type, str], tuple[float, list[dict]]] = {}


class OpenRepoSource(Source):
    """Base class for open GitHub repository sources (no authentication).

    Subclasses must set ``name`` and ``repo``
    (``"owner/name"``). They may override ``branch``, ``creator``,
    ``license``, ``model_exts`` (extensions surfaced by search and
    considered model files), and ``all_exts`` (if set, restricts the related
    files returned by :meth:`get` to these extensions plus ``model_exts``).
    """

    repo: str = ""
    branch: str = "main"
    creator: str = ""
    license: str = ""
    default_page_size = 100

    #: Searchable / downloadable model extensions.
    model_exts: frozenset[str] = frozenset({".stl", ".obj", ".3mf", ".ply", ".step", ".stp"})
    #: If set, ``get()`` only includes related files with these extensions
    #: (plus :attr:`model_exts`).  If ``None``, every non-empty blob in the
    #: model's directory is included.
    all_exts: frozenset[str] | None = None

    _CACHE_TTL: float = 86400.0  # 24 hours

    @property
    def tree_url(self) -> str:
        """GitHub Trees API URL for the configured branch."""
        return f"https://api.github.com/repos/{self.repo}/git/trees/{self.branch}?recursive=1"

    @property
    def raw_base(self) -> str:
        """Base URL for raw file downloads from the configured branch."""
        return f"https://raw.githubusercontent.com/{self.repo}/{self.branch}/"

    @property
    def repo_page_url(self) -> str:
        """Human-facing GitHub repository URL."""
        return f"https://github.com/{self.repo}"

    @classmethod
    def clear_cache(cls) -> None:
        """Clear the cached tree for this class (and its subclasses)."""
        for key in list(_TREE_CACHES):
            owner = key[0]
            if owner is cls or (isinstance(owner, type) and issubclass(owner, cls)):
                del _TREE_CACHES[key]

    async def is_available(self) -> bool:
        """Always available — these repositories are fully public."""
        return True

    async def _get_tree(self) -> list[dict]:
        """Return the cached tree or fetch it from the GitHub Trees API.

        The tree is cached for :attr:`_CACHE_TTL` seconds per concrete
        subclass, shared across all instances of that subclass.
        """
        cls = type(self)
        url = self.tree_url
        key = (cls, url)
        now = time.time()
        cached = _TREE_CACHES.get(key)
        if cached is not None and (now - cached[0]) < cls._CACHE_TTL:
            return cached[1]

        logger.debug("%s: fetching tree from %s", cls.__name__, url)
        async with HTTPClient(headers=_GITHUB_HEADERS) as client:
            data = await client.get(url)

        tree: list[dict] = data.get("tree", [])
        _TREE_CACHES[key] = (now, tree)
        logger.debug("%s: cached %d tree entries", cls.__name__, len(tree))
        return tree

    def _entry_to_result(self, entry: dict) -> SearchResult | None:
        """Convert a GitHub tree entry into a :class:`SearchResult`.

        Returns ``None`` if the entry has no path.
        """
        path = entry.get("path", "")
        if not path:
            return None

        filename = path.rsplit("/", 1)[-1]
        title = filename.rsplit(".", 1)[0].replace("-", " ").replace("_", " ")

        parts = path.split("/")
        parent = parts[-2] if len(parts) > 1 else ""
        repo_slug = self.repo.rsplit("/", 1)[-1]
        ext = path.rsplit(".", 1)[-1].lower() if "." in filename else ""

        tags = ["open", repo_slug]
        if parent:
            tags.append(parent)
        if ext:
            tags.append(ext)

        description = f"Open repository model from {self.repo}"
        if parent:
            description = f"{description} in {parent}"

        blob_url = f"{self.repo_page_url}/blob/{self.branch}/{urllib.parse.quote(path)}"

        return SearchResult(
            id=urllib.parse.quote(path, safe=""),
            source=self.name,
            title=title,
            description=description,
            url=blob_url,
            thumbnail_url=None,
            creator=self.creator or None,
            license=self.license or None,
            likes=0,
            downloads=0,
            tags=tags,
        )

    def _entry_to_file(self, entry: dict) -> SourceFile:
        """Convert a GitHub tree entry into a :class:`SourceFile`."""
        path = entry["path"]
        name = path.rsplit("/", 1)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        return SourceFile(
            name=name,
            url=self.raw_base + urllib.parse.quote(path, safe="/"),
            size_bytes=entry.get("size") or None,
            format=_FMT_MAP.get(ext, FileFormat.OTHER),
        )

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search repository models by case-insensitive path substring."""
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        tree = await self._get_tree()
        query_lower = query.lower()

        matching = [
            entry
            for entry in tree
            if entry.get("type") == "blob"
            and entry.get("path")
            and query_lower in entry["path"].lower()
            and any(entry["path"].lower().endswith(ext) for ext in self.model_exts)
        ]

        results: list[SearchResult] = []
        for entry in matching[:limit]:
            result = self._entry_to_result(entry)
            if result is not None:
                results.append(result)
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details for a URL-encoded repository path.

        ``model_id`` is the percent-encoded path returned in
        :attr:`SearchResult.id`.  All non-empty blobs in the same directory
        (optionally restricted by :attr:`all_exts`) are returned as files.
        """
        path = urllib.parse.unquote(model_id)
        tree = await self._get_tree()

        entry = next(
            (e for e in tree if e.get("type") == "blob" and e.get("path") == path),
            None,
        )
        if entry is None:
            raise ValueError(f"{self.name.value} model not found: {path!r}")

        directory = "/".join(path.split("/")[:-1])
        dir_prefix = directory + "/" if directory else ""
        allowed_exts: frozenset[str] | None = None
        if self.all_exts is not None:
            allowed_exts = frozenset(e.lower() for e in self.all_exts) | frozenset(
                e.lower() for e in self.model_exts
            )

        related = [
            e
            for e in tree
            if e.get("type") == "blob"
            and e.get("path")
            and e["path"].startswith(dir_prefix)
            and e.get("size", 0) > 0
            and (
                allowed_exts is None or any(e["path"].lower().endswith(ext) for ext in allowed_exts)
            )
        ]

        files = [self._entry_to_file(e) for e in related]

        main_result = self._entry_to_result(entry)
        if main_result is None:
            raise ValueError(f"{self.name.value} model not found: {path!r}")

        result_dict = main_result.model_dump()
        result_dict["description"] = f"Open repository model — {directory or path}"
        return ModelDetail(
            **result_dict,
            files=files,
            images=[],
        )
