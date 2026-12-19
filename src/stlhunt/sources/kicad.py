"""KiCad official 3D package library source — GitLab-hosted, no auth required.

The official KiCad 3D model library (``kicad/libraries/kicad-packages3D``) is
hosted on GitLab and contains STEP (``.step``/``.stp``) and VRML (``.wrl``)
models for electronic components.  Files are fetched directly from GitLab raw
URLs with no authentication.

The full repository tree is fetched through the GitLab Repository Tree API
(paginated, 100 entries per page) and cached in memory for 24 hours.
"""

from __future__ import annotations

import logging
import time
import urllib.parse

import httpx

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

PROJECT = "kicad/libraries/kicad-packages3D"
BRANCH = "master"
API_BASE = f"https://gitlab.com/api/v4/projects/{urllib.parse.quote(PROJECT, safe='')}"
PER_PAGE = 100
MAX_PAGES = 500

_FMT_MAP: dict[str, FileFormat] = {
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "wrl": FileFormat.OTHER,
}

# Module-level cache keyed by concrete subclass so each subclass gets its own
# 24-hour cache that survives across instances.
_TREE_CACHES: dict[type, tuple[float, list[dict]]] = {}


class KiCadSource(Source):
    """Source adapter for KiCad's official 3D package library on GitLab."""

    name = SourceName.KICAD
    default_page_size = 100
    creator = "KiCad"
    license = "CC-BY-SA-4.0 with KiCad Libraries Exception"

    model_exts: frozenset[str] = frozenset({".step", ".stp", ".wrl"})

    _CACHE_TTL: float = 86400.0  # 24 hours

    @classmethod
    def tree_page_url(cls, page: int) -> str:
        """GitLab API URL for one page of the recursive repository tree."""
        return (
            f"{API_BASE}/repository/tree"
            f"?ref={BRANCH}&recursive=true&per_page={PER_PAGE}&page={page}"
        )

    @property
    def raw_base(self) -> str:
        """Base URL for raw file downloads."""
        return f"https://gitlab.com/{PROJECT}/-/raw/{BRANCH}/"

    @property
    def page_base(self) -> str:
        """Base URL for human-facing blob pages."""
        return f"https://gitlab.com/{PROJECT}/-/blob/{BRANCH}/"

    @classmethod
    def clear_cache(cls) -> None:
        """Clear the cached tree for this class (and its subclasses)."""
        for key in list(_TREE_CACHES):
            owner = key
            if owner is cls or (isinstance(owner, type) and issubclass(owner, cls)):
                del _TREE_CACHES[key]

    async def is_available(self) -> bool:
        """Always available — the KiCad library is fully public."""
        return True

    async def _get_tree(self) -> list[dict]:
        """Return the cached tree or fetch all pages from the GitLab API.

        The tree is cached for :attr:`_CACHE_TTL` seconds per concrete
        subclass, shared across all instances of that subclass.
        """
        cls = type(self)
        now = time.time()
        cached = _TREE_CACHES.get(cls)
        if cached is not None and (now - cached[0]) < cls._CACHE_TTL:
            return cached[1]

        tree: list[dict] = []
        page = 1
        async with HTTPClient() as client:
            while page <= MAX_PAGES:
                url = cls.tree_page_url(page)
                logger.debug("%s: fetching tree page %d", cls.__name__, page)
                data = await client.get(url)
                if not isinstance(data, list):
                    raise ValueError(
                        f"{cls.__name__}: unexpected GitLab tree response on page {page}"
                    )
                tree.extend(data)
                if len(data) < PER_PAGE:
                    break
                page += 1

        _TREE_CACHES[cls] = (now, tree)
        logger.debug("%s: cached %d tree entries", cls.__name__, len(tree))
        return tree

    def _entry_to_result(self, entry: dict) -> SearchResult | None:
        """Convert a GitLab tree entry into a :class:`SearchResult`."""
        path = entry.get("path", "")
        if not path:
            return None

        filename = path.rsplit("/", 1)[-1]
        title = filename.rsplit(".", 1)[0].replace("-", " ").replace("_", " ")

        parts = path.split("/")
        parent = parts[-2] if len(parts) > 1 else ""
        repo_slug = PROJECT.rsplit("/", 1)[-1]
        ext = path.rsplit(".", 1)[-1].lower() if "." in filename else ""

        tags = ["open", repo_slug]
        if parent:
            tags.append(parent)
        if ext:
            tags.append(ext)

        description = f"KiCad 3D package model from {PROJECT}"
        if parent:
            description = f"{description} in {parent}"

        page_url = self.page_base + urllib.parse.quote(path)

        return SearchResult(
            id=urllib.parse.quote(path, safe=""),
            source=self.name,
            title=title,
            description=description,
            url=page_url,
            thumbnail_url=None,
            creator=self.creator or None,
            license=self.license or None,
            likes=0,
            downloads=0,
            tags=tags,
        )

    def _entry_to_file(self, entry: dict) -> SourceFile:
        """Convert a GitLab tree entry into a :class:`SourceFile`."""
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
        """Search KiCad 3D models by case-insensitive path substring.

        Returns 3D model files only (``.step``, ``.stp``, ``.wrl``).  On any
        HTTP or network error, logs a warning and returns an empty list.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        try:
            tree = await self._get_tree()
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "KiCad search failed (HTTP %s): %s",
                exc.response.status_code,
                exc,
            )
            return []
        except httpx.HTTPError as exc:
            logger.warning("KiCad search failed (HTTP error): %s", exc)
            return []
        except Exception as exc:
            logger.warning("KiCad search failed (unexpected error): %s", exc)
            return []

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
        :attr:`SearchResult.id`.  Related ``.step``/``.stp``/``.wrl`` files in
        the same directory are returned as files.
        """
        path = urllib.parse.unquote(model_id)
        tree = await self._get_tree()

        entry = next(
            (e for e in tree if e.get("type") == "blob" and e.get("path") == path),
            None,
        )
        if entry is None:
            raise ValueError(f"kicad model not found: {path!r}")

        directory = "/".join(path.split("/")[:-1])

        related = [
            e
            for e in tree
            if e.get("type") == "blob"
            and e.get("path")
            and (e["path"].rsplit("/", 1)[0] if "/" in e["path"] else "") == directory
            and any(e["path"].lower().endswith(ext) for ext in self.model_exts)
        ]

        files = [self._entry_to_file(e) for e in related]

        main_result = self._entry_to_result(entry)
        if main_result is None:
            raise ValueError(f"kicad model not found: {path!r}")

        result_dict = main_result.model_dump()
        result_dict["description"] = f"KiCad 3D package model — {directory or path}"
        return ModelDetail(
            **result_dict,
            files=files,
            images=[],
        )
