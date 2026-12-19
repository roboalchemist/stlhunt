"""NASA 3D Resources source — GitHub-hosted, no auth required.

~342 printable STL files available in the ``3D Printing/`` directory, plus
additional models (GLB, OBJ, FBX, BLEND, 3DS) in ``3D Models/``.

Files are downloaded directly from raw.githubusercontent.com (no auth,
public domain). The full file tree is fetched once from the GitHub Trees API
and cached in memory for 24 hours.
"""

from __future__ import annotations

import logging
import time
import urllib.parse

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

TREE_URL = "https://api.github.com/repos/nasa/NASA-3D-Resources/git/trees/master?recursive=1"
RAW_BASE = "https://raw.githubusercontent.com/nasa/NASA-3D-Resources/master/"

# 3D printable file extensions (what we surface in search results)
PRINTABLE_EXTS = {".stl", ".obj", ".3mf", ".ply"}
# All recognisable model extensions (broader set for get() file list)
MODEL_EXTS = {".stl", ".obj", ".fbx", ".glb", ".gltf", ".blend", ".3ds", ".7z"}

_FMT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}

_GITHUB_HEADERS = {
    "Accept": "application/vnd.github.v3+json",
}


class NASA3DSource(Source):
    """NASA 3D Resources source adapter.

    Fetches the full GitHub tree once and caches it for 24 hours.
    Search is a case-insensitive substring filter over path components.
    No authentication is required — the repo is fully public.
    """

    name = SourceName.NASA3D
    default_page_size = 100

    # Class-level tree cache shared across all instances
    _tree_cache: list[dict] | None = None
    _cache_time: float = 0.0
    _CACHE_TTL: float = 86400.0  # 24 hours

    async def is_available(self) -> bool:
        """Always available — no credentials required."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search NASA 3D Resources by keyword in path.

        Loads the full file tree (cached 24 h) and filters blob entries whose
        path contains the query as a case-insensitive substring.  Only
        printable model extensions (.stl, .obj, .3mf, .ply) are surfaced.

        Args:
            query: Search keywords (case-insensitive substring match).
            limit: Maximum number of results to return.

        Returns:
            Up to *limit* :class:`~stlhunt.models.SearchResult` objects.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        tree = await self._get_tree()
        query_lower = query.lower()

        matching = [
            entry
            for entry in tree
            if entry.get("type") == "blob"
            and query_lower in entry["path"].lower()
            and any(entry["path"].lower().endswith(ext) for ext in PRINTABLE_EXTS)
        ]

        by_stem, by_dir = self._preview_maps(tree)
        results: list[SearchResult] = []
        for entry in matching[:limit]:
            path = entry.get("path", "")
            directory, _, filename = path.rpartition("/")
            stem = filename.rsplit(".", 1)[0].lower()
            thumbnail = by_stem.get((directory, stem)) or by_dir.get(directory)
            result = self._entry_to_result(entry, thumbnail_url=thumbnail)
            if result is not None:
                results.append(result)
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details by ID.

        The *model_id* is the URL-percent-encoded path from the tree (as
        returned by :meth:`search`).

        Args:
            model_id: URL-encoded path, e.g.
                ``3D%20Printing%2FApollo%2011%20-%20Landing%20Site%2FApollo%2011%20-%20Landing%20Site.stl``

        Returns:
            A :class:`~stlhunt.models.ModelDetail` with all related files
            from the same directory and empty ``images``.

        Raises:
            ValueError: If the path is not found in the tree.
        """
        path = urllib.parse.unquote(model_id)
        tree = await self._get_tree()

        entry = next((e for e in tree if e.get("path") == path), None)
        if entry is None:
            raise ValueError(f"NASA3D model not found: {path!r}")

        # Collect all related files from the same directory
        directory = "/".join(path.split("/")[:-1])
        dir_prefix = directory + "/" if directory else ""
        related = [
            e
            for e in tree
            if e.get("type") == "blob" and e["path"].startswith(dir_prefix) and e.get("size", 0) > 0
        ]

        files = [self._entry_to_file(e) for e in related]

        by_stem, by_dir = self._preview_maps(tree)
        filename = path.rsplit("/", 1)[-1]
        stem = filename.rsplit(".", 1)[0].lower()
        thumbnail = by_stem.get((directory, stem)) or by_dir.get(directory)
        main_result = self._entry_to_result(entry, thumbnail_url=thumbnail)
        if main_result is None:
            raise ValueError(f"NASA3D model not found: {path!r}")

        result_dict = main_result.model_dump()
        result_dict["description"] = f"NASA 3D Resource — {directory or path}"
        return ModelDetail(
            **result_dict,
            files=files,
            images=[thumbnail] if thumbnail else [],
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _preview_maps(tree: list[dict]) -> tuple[dict[tuple[str, str], str], dict[str, str]]:
        """Index sibling PNG/JPG previews by (directory, model stem) and directory."""
        by_stem: dict[tuple[str, str], str] = {}
        by_dir: dict[str, str] = {}
        image_exts = (".png", ".jpg", ".jpeg", ".webp")
        for entry in tree:
            path = entry.get("path", "")
            if entry.get("type") != "blob" or not path.lower().endswith(image_exts):
                continue
            directory, _, filename = path.rpartition("/")
            url = RAW_BASE + urllib.parse.quote(path)
            stem = filename.rsplit(".", 1)[0].lower()
            by_stem.setdefault((directory, stem), url)
            by_dir.setdefault(directory, url)
        return by_stem, by_dir

    def _entry_to_result(
        self, entry: dict, thumbnail_url: str | None = None
    ) -> SearchResult | None:
        """Convert a GitHub tree entry to a SearchResult.

        Returns *None* if the path is empty or malformed.
        """
        path = entry.get("path", "")
        if not path:
            return None

        encoded_path = urllib.parse.quote(path)
        github_url = f"https://github.com/nasa/NASA-3D-Resources/blob/master/{encoded_path}"

        # Human-readable name: filename without extension, dashes/underscores -> spaces
        name_with_ext = path.split("/")[-1]
        name = name_with_ext.rsplit(".", 1)[0].replace("-", " ").replace("_", " ")

        # Use the immediate parent folder as a category label
        parts = path.split("/")
        folder = parts[1] if len(parts) > 2 else parts[0]

        # Tags: source, folder slug, file extension
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        tags = ["nasa", folder.lower().replace(" ", "-")]
        if ext:
            tags.append(ext)

        return SearchResult(
            id=urllib.parse.quote(path, safe=""),
            source=SourceName.NASA3D,
            title=name,
            description=f"NASA 3D Resource in {folder}",
            url=github_url,
            thumbnail_url=thumbnail_url,
            creator="NASA",
            likes=0,
            downloads=0,
            tags=tags,
        )

    def _entry_to_file(self, entry: dict) -> SourceFile:
        """Convert a GitHub tree entry to a SourceFile."""
        path = entry["path"]
        encoded_path = urllib.parse.quote(path, safe="")
        name = path.split("/")[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        return SourceFile(
            name=name,
            url=RAW_BASE + encoded_path,
            size_bytes=entry.get("size") or None,
            format=_FMT_MAP.get(ext, FileFormat.OTHER),
        )

    async def _get_tree(self) -> list[dict]:
        """Return the cached tree or fetch it from the GitHub Trees API.

        Uses a 24-hour in-memory TTL.  The cache is stored at the class level
        so it is shared across all :class:`NASA3DSource` instances within a
        process.
        """
        now = time.time()
        cls = self.__class__
        if cls._tree_cache is not None and (now - cls._cache_time) < cls._CACHE_TTL:
            return cls._tree_cache

        logger.debug("NASA3D: fetching tree from GitHub API")
        async with HTTPClient(headers=_GITHUB_HEADERS) as client:
            data = await client.get(TREE_URL)

        tree: list[dict] = data.get("tree", [])
        cls._tree_cache = tree
        cls._cache_time = now
        logger.debug("NASA3D: cached %d tree entries", len(tree))
        return tree
