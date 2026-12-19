"""VoronDesign multi-repository source adapter — public GitHub, no auth.

VoronDesign publishes its printer, toolhead, and community mod files across
several GitHub repositories.  This adapter fetches each repository's full file
tree from the GitHub Trees API (cached for 24 hours), searches the combined
set of model files, and groups sibling files in the same directory into a
:class:`~stlhunt.models.ModelDetail`.

Search result IDs encode both the repository slug and the URL-encoded path,
e.g. ``Voron-2:Files%2FSTLs%2F...``.  A bare URL-encoded path is also accepted
by :meth:`VoronSource.get` as long as it matches a single repository.
"""

from __future__ import annotations

import asyncio
import logging
import time
import urllib.parse

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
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

# (GitHub "owner/name" repository, git ref/branch)
REPOS: tuple[tuple[str, str], ...] = (
    ("VoronDesign/Voron-2", "Voron2.4"),
    ("VoronDesign/Voron-Trident", "main"),
    ("VoronDesign/Voron-0", "Voron0.2r1"),
    ("VoronDesign/Voron-Stealthburner", "main"),
    ("VoronDesign/VoronUsers", "main"),
)

# Module-level cache keyed by (concrete subclass, tree URL) so caches survive
# across instances and never collide between classes/URLs.
_TREE_CACHES: dict[tuple[type, str], tuple[float, list[dict]]] = {}


class VoronSource(Source):
    """Source adapter for the VoronDesign multi-repository organization."""

    name = SourceName.VORON
    default_page_size = 100
    creator = "VoronDesign community"
    license = "GPL-3.0"

    repos: tuple[tuple[str, str], ...] = REPOS

    #: Searchable / downloadable model extensions.
    model_exts: frozenset[str] = frozenset(
        {".stl", ".step", ".stp", ".f3d", ".dxf", ".3mf", ".scad", ".obj", ".ply"}
    )
    #: Related files returned by :meth:`get` for the model's directory.
    all_exts: frozenset[str] = model_exts | frozenset({".png"})

    _CACHE_TTL: float = 86400.0  # 24 hours

    @classmethod
    def clear_cache(cls) -> None:
        """Clear cached repository trees for this class (and subclasses)."""
        for key in list(_TREE_CACHES):
            owner = key[0]
            if owner is cls or (isinstance(owner, type) and issubclass(owner, cls)):
                del _TREE_CACHES[key]

    async def is_available(self) -> bool:
        """Always available — all repositories are fully public."""
        return True

    @staticmethod
    def _tree_url(repo: str, ref: str) -> str:
        return f"https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"

    @staticmethod
    def _raw_base(repo: str, ref: str) -> str:
        return f"https://raw.githubusercontent.com/{repo}/{ref}/"

    @staticmethod
    def _repo_slug(repo: str) -> str:
        return repo.rsplit("/", 1)[-1]

    @classmethod
    def _is_model_path(cls, path: str) -> bool:
        lower = path.lower()
        return any(lower.endswith(ext) for ext in cls.model_exts)

    @classmethod
    def _is_allowed_path(cls, path: str) -> bool:
        lower = path.lower()
        return any(lower.endswith(ext) for ext in cls.all_exts)

    async def _fetch_tree(self, repo: str, ref: str) -> list[dict]:
        """Return the cached tree for ``repo@ref`` or fetch it from GitHub."""
        cls = type(self)
        url = self._tree_url(repo, ref)
        key = (cls, url)
        now = time.time()
        cached = _TREE_CACHES.get(key)
        if cached is not None and (now - cached[0]) < cls._CACHE_TTL:
            return cached[1]

        logger.debug("%s: fetching tree from %s", cls.__name__, url)
        async with HTTPClient(headers=_GITHUB_HEADERS) as client:
            data = await client.get(url)

        tree: list[dict] = data.get("tree", []) if isinstance(data, dict) else []
        _TREE_CACHES[key] = (now, tree)
        logger.debug("%s: cached %d tree entries for %s", cls.__name__, len(tree), url)
        return tree

    async def _safe_tree(self, repo: str, ref: str) -> tuple[str, str, list[dict]] | None:
        """Fetch one repo tree, logging and returning ``None`` on failure."""
        try:
            tree = await self._fetch_tree(repo, ref)
        except Exception as exc:  # per-repo graceful degradation
            logger.warning("Voron: failed to fetch tree for %s@%s: %s", repo, ref, exc)
            return None
        return repo, ref, tree

    async def _load_trees(self) -> list[tuple[str, str, list[dict]]]:
        """Fetch all repository trees concurrently, skipping failed ones."""
        loaded = await asyncio.gather(*(self._safe_tree(repo, ref) for repo, ref in self.repos))
        return [item for item in loaded if item is not None]

    def _entry_to_result(self, repo: str, ref: str, entry: dict) -> SearchResult | None:
        """Convert a GitHub tree entry into a :class:`SearchResult`."""
        path = entry.get("path", "")
        if not path:
            return None

        filename = path.rsplit("/", 1)[-1]
        title = filename.rsplit(".", 1)[0].replace("-", " ").replace("_", " ")

        parts = path.split("/")
        parent = parts[-2] if len(parts) > 1 else ""
        repo_slug = self._repo_slug(repo)
        ext = path.rsplit(".", 1)[-1].lower() if "." in filename else ""

        tags = ["open", "voron", repo_slug]
        if parent:
            tags.append(parent)
        if ext:
            tags.append(ext)

        description = f"Open repository model from {repo}"
        if parent:
            description = f"{description} in {parent}"

        encoded_path = urllib.parse.quote(path, safe="")
        blob_url = f"https://github.com/{repo}/blob/{ref}/{urllib.parse.quote(path, safe='/')}"

        return SearchResult(
            id=f"{repo_slug}:{encoded_path}",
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

    def _entry_to_file(self, repo: str, ref: str, entry: dict) -> SourceFile:
        """Convert a GitHub tree entry into a :class:`SourceFile`."""
        path = entry["path"]
        name = path.rsplit("/", 1)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        return SourceFile(
            name=name,
            url=self._raw_base(repo, ref) + urllib.parse.quote(path, safe="/"),
            size_bytes=entry.get("size") or None,
            format=_FMT_MAP.get(ext, FileFormat.OTHER),
        )

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search all Voron repositories by case-insensitive path substring."""
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        query_lower = query.lower()
        trees = await self._load_trees()

        results: list[SearchResult] = []
        for repo, ref, tree in trees:
            for entry in tree:
                if entry.get("type") != "blob" or not entry.get("path"):
                    continue
                path = entry["path"]
                if query_lower not in path.lower():
                    continue
                if not self._is_model_path(path):
                    continue
                result = self._entry_to_result(repo, ref, entry)
                if result is None:
                    continue
                results.append(result)
                if len(results) >= limit:
                    return results
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details by ``repo_slug:encoded_path`` or encoded path.

        A bare URL-encoded path is accepted only when it matches a single
        repository.  Files in the model's directory restricted to
        :attr:`all_exts` (and non-zero size) are returned.
        """
        trees = await self._load_trees()

        if ":" in model_id:
            slug, encoded_path = model_id.split(":", 1)
            path = urllib.parse.unquote(encoded_path)
            slug_lower = slug.lower()
            matches = [item for item in trees if self._repo_slug(item[0]).lower() == slug_lower]
            if not matches:
                raise ValueError(f"{self.name.value} model not found: {model_id!r}")
            repo, ref, tree = matches[0]
        else:
            path = urllib.parse.unquote(model_id)
            matches = []
            for repo, ref, tree in trees:
                entry = self._find_blob(tree, path)
                if entry is not None:
                    matches.append((repo, ref, tree, entry))
            if not matches:
                raise ValueError(f"{self.name.value} model not found: {path!r}")
            if len(matches) > 1:
                raise ValueError(f"{self.name.value} model id is ambiguous: {path!r}")
            repo, ref, tree, _ = matches[0]

        entry = self._find_blob(tree, path)
        if entry is None:
            raise ValueError(f"{self.name.value} model not found: {path!r}")

        directory = "/".join(path.split("/")[:-1])
        dir_prefix = directory + "/" if directory else ""
        related = [
            e
            for e in tree
            if e.get("type") == "blob"
            and e.get("path")
            and e["path"].startswith(dir_prefix)
            and (e.get("size") or 0) > 0
            and self._is_allowed_path(e["path"])
        ]
        files = [self._entry_to_file(repo, ref, e) for e in related]

        main_result = self._entry_to_result(repo, ref, entry)
        if main_result is None:
            raise ValueError(f"{self.name.value} model not found: {path!r}")

        result_dict = main_result.model_dump()
        result_dict["description"] = f"Open repository model — {directory or path}"
        return ModelDetail(**result_dict, files=files, images=[])

    @staticmethod
    def _find_blob(tree: list[dict], path: str) -> dict | None:
        return next(
            (e for e in tree if e.get("type") == "blob" and e.get("path") == path),
            None,
        )
