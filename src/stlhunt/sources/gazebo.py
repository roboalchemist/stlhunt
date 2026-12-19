"""Gazebo Fuel source — public REST API, no authentication required.

Search uses the documented model listing endpoint::

    GET https://fuel.gazebosim.org/1.0/models?q=<query>&per_page=<limit>

The list response includes metadata (name, owner, description, likes,
downloads, license, filesize) but does not enumerate the individual files that
make up a model.  :meth:`GazeboFuelSource.get` therefore fetches the model
detail endpoint (``/1.0/{owner}/models/{name}``) and its file tree
(``/1.0/{owner}/models/{name}/tip/files``).  Each leaf in ``file_tree`` is
exposed as a downloadable ``SourceFile``; if the file tree is unavailable the
model archive (``/1.0/{owner}/models/{name}.zip``) is used as a fallback.
"""

from __future__ import annotations

import logging
import urllib.parse

import httpx

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://fuel.gazebosim.org/1.0/models"
MEDIA_BASE = "https://fuel.gazebosim.org/1.0"

_FILE_EXT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}
_IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp"}


def _format_from_filename(name: str) -> FileFormat:
    """Infer FileFormat from a filename or extension string."""
    if "." in name:
        ext = name.rsplit(".", 1)[-1].lower()
    else:
        ext = name.lower()
    return _FILE_EXT_MAP.get(ext, FileFormat.OTHER)


def _as_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _model_url(owner: str, name: str) -> str:
    owner_q = urllib.parse.quote(owner, safe="")
    name_q = urllib.parse.quote(name, safe="")
    return f"{MEDIA_BASE}/{owner_q}/models/{name_q}"


def _raw_file_url(owner: str, name: str, rel_path: str) -> str:
    quoted = urllib.parse.quote(rel_path.lstrip("/"), safe="/")
    return f"{_model_url(owner, name)}/tip/files/{quoted}"


def _flatten_file_tree(nodes: object) -> list[str]:
    """Flatten Fuel's nested ``file_tree`` into relative leaf file paths."""
    if not isinstance(nodes, list):
        return []
    paths: list[str] = []

    def _walk(items: list, parent: str) -> None:
        for node in items:
            if not isinstance(node, dict):
                continue
            raw_path = node.get("path")
            if isinstance(raw_path, str) and raw_path.strip():
                full_path = raw_path.strip()
            elif isinstance(node.get("name"), str) and node["name"].strip():
                part = node["name"].strip().strip("/")
                full_path = f"{parent.rstrip('/')}/{part}" if parent else f"/{part}"
            else:
                continue
            if not full_path.startswith("/"):
                full_path = "/" + full_path
            children = node.get("children")
            if isinstance(children, list) and children:
                _walk(children, full_path)
            else:
                rel = full_path.lstrip("/")
                if rel and rel not in paths:
                    paths.append(rel)

    _walk(nodes, "")
    return paths


def _is_image_path(rel_path: str) -> bool:
    lowered = rel_path.lower()
    ext = lowered.rsplit(".", 1)[-1] if "." in lowered else ""
    return ext in _IMAGE_EXTS or lowered.startswith("thumbnails/")


class GazeboFuelSource(Source):
    """Source adapter for the Gazebo Fuel REST API (no auth required)."""

    name = SourceName.GAZEBO
    default_page_size = 20
    max_page_size = 100
    creator = "Gazebo Fuel"
    license = "Per-model licenses (check model)"

    async def is_available(self) -> bool:
        """Always available — no credentials required."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Gazebo Fuel models by keyword.

        Calls ``GET /1.0/models?q=<query>&per_page=<limit>``.  HTTP or payload
        errors are logged and result in an empty list.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        params = {"q": query, "per_page": self.request_page_size(limit)}
        try:
            async with HTTPClient() as client:
                data = await client.get(BASE_URL, params=params)
        except Exception as exc:
            logger.warning("Gazebo Fuel search failed: %s; returning empty results", exc)
            return []

        if not isinstance(data, list):
            logger.warning("Gazebo Fuel search returned unexpected payload")
            return []

        results: list[SearchResult] = []
        for item in data:
            result = self._item_to_result(item)
            if result is not None:
                results.append(result)
        return results[:limit]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details by ``owner/name`` or ``name``.

        Uses ``GET /1.0/{owner}/models/{name}`` for metadata, then
        ``GET /1.0/{owner}/models/{name}/tip/files`` for the file tree.  Each
        leaf file is exposed with a direct ``/tip/files/<path>`` URL; if the
        file tree cannot be read the ``.zip`` archive endpoint is used instead.

        Raises:
            ValueError: If *model_id* is malformed, the request fails, or the
                model is not found.
        """
        if not model_id or not model_id.strip():
            raise ValueError(f"Invalid Gazebo Fuel model id: {model_id!r}")

        raw_id = model_id.strip()
        if "/" in raw_id:
            owner, name = raw_id.split("/", 1)
            owner = owner.strip()
            name = name.strip()
            if not owner or not name:
                raise ValueError(f"Invalid Gazebo Fuel model id: {model_id!r}")
        else:
            owner, name = None, raw_id

        detail_data: dict | None = None
        file_tree_data: object = None
        async with HTTPClient() as client:
            if owner is None:
                owner, name, matched = await self._resolve_with_list(client, name, model_id)
                if owner is None:
                    detail_data = matched
            if detail_data is None:
                assert owner is not None
                detail_url = _model_url(owner, name)
                try:
                    data = await client.get(detail_url)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 404:
                        raise ValueError(f"Gazebo Fuel model not found: {model_id!r}") from exc
                    raise ValueError(
                        f"Failed to fetch Gazebo Fuel model {model_id!r}: {exc}"
                    ) from exc
                except Exception as exc:
                    raise ValueError(
                        f"Failed to fetch Gazebo Fuel model {model_id!r}: {exc}"
                    ) from exc
                if not isinstance(data, dict):
                    raise ValueError(f"Unexpected Gazebo Fuel response while fetching {model_id!r}")
                detail_data = data
                detail_owner = data.get("owner") or owner
                detail_name = data.get("name")
                if (
                    not isinstance(detail_owner, str)
                    or not detail_owner
                    or not isinstance(detail_name, str)
                    or not detail_name
                ):
                    raise ValueError(f"Unexpected Gazebo Fuel response while fetching {model_id!r}")
                owner, name = detail_owner, detail_name
                files_url = f"{_model_url(owner, name)}/tip/files"
                try:
                    file_tree_data = await client.get(files_url)
                except Exception as exc:
                    logger.warning(
                        "Gazebo Fuel file tree unavailable for %s/%s: %s", owner, name, exc
                    )
                    file_tree_data = None

        if detail_data is None:
            raise ValueError(f"Gazebo Fuel model not found: {model_id!r}")

        result = self._item_to_result(detail_data)
        if result is None:
            raise ValueError(f"Gazebo Fuel model not found: {model_id!r}")

        tree_paths: list[str] = []
        if isinstance(file_tree_data, dict):
            tree_paths = _flatten_file_tree(file_tree_data.get("file_tree"))
        elif file_tree_data is not None:
            logger.warning("Gazebo Fuel file tree returned unexpected payload")

        files: list[SourceFile] = []
        images: list[str] = []
        if owner and name:
            files = self._files_from_paths(owner, name, tree_paths)
            for rel_path in tree_paths:
                if _is_image_path(rel_path):
                    url = _raw_file_url(owner, name, rel_path)
                    if url not in images:
                        images.append(url)
        if result.thumbnail_url and result.thumbnail_url not in images:
            images.insert(0, result.thumbnail_url)
        if not files:
            files = self._extract_files(detail_data)
        if not files and owner and name:
            zip_name = f"{name}.zip"
            files = [
                SourceFile(
                    name=zip_name,
                    url=f"{_model_url(owner, name)}.zip",
                    size_bytes=_as_int(detail_data.get("filesize")) or None,
                    format=_format_from_filename(zip_name),
                )
            ]

        categories = [
            c.strip()
            for c in (detail_data.get("categories") or [])
            if isinstance(c, str) and c.strip()
        ]
        metadata = {
            "version": detail_data.get("version"),
            "filesize": detail_data.get("filesize"),
            "license_url": detail_data.get("license_url"),
            "license_id": detail_data.get("license_id"),
        }
        return ModelDetail(
            **result.model_dump(),
            files=files,
            images=images,
            categories=categories,
            metadata={k: v for k, v in metadata.items() if v is not None},
        )

    async def _resolve_with_list(
        self, client: HTTPClient, name: str, model_id: str
    ) -> tuple[str | None, str, dict]:
        """Resolve a bare model name to ``owner/name`` via the list endpoint."""
        params = {"q": name, "per_page": 100}
        try:
            data = await client.get(BASE_URL, params=params)
        except Exception as exc:
            raise ValueError(f"Failed to fetch Gazebo Fuel model {model_id!r}: {exc}") from exc

        if not isinstance(data, list):
            raise ValueError(f"Unexpected Gazebo Fuel response while fetching {model_id!r}")

        matched: dict | None = None
        for item in data:
            if isinstance(item, dict) and item.get("name") == name:
                matched = item
                break
        if matched is None:
            raise ValueError(f"Gazebo Fuel model not found: {model_id!r}")
        item_owner = matched.get("owner")
        if isinstance(item_owner, str) and item_owner.strip():
            return item_owner.strip(), name, matched
        return None, name, matched

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _item_to_result(self, item: object) -> SearchResult | None:
        """Convert a Gazebo Fuel model dict to a SearchResult."""
        if not isinstance(item, dict):
            return None
        name = item.get("name")
        if not isinstance(name, str) or not name:
            return None
        owner = item.get("owner")
        owner_str = owner if isinstance(owner, str) and owner else None

        model_id = f"{owner_str}/{name}" if owner_str else name
        if owner_str:
            url = f"https://app.gazebosim.org/{owner_str}/fuel/models/{name}"
        else:
            url = f"https://fuel.gazebosim.org/1.0/models?q={urllib.parse.quote(name)}"

        license_value = item.get("license_name") or item.get("license_url") or None
        thumbnail = item.get("thumbnail_url")
        if not isinstance(thumbnail, str) or not thumbnail:
            thumbnail = None
        elif thumbnail.startswith("/"):
            thumbnail = MEDIA_BASE + thumbnail

        tags: list[str] = []
        raw_tags = item.get("tags")
        if isinstance(raw_tags, list):
            for tag in raw_tags:
                if isinstance(tag, str) and tag.strip() and tag.strip() not in tags:
                    tags.append(tag.strip())

        return SearchResult(
            id=model_id,
            source=SourceName.GAZEBO,
            title=name,
            description=item.get("description") or None,
            url=url,
            thumbnail_url=thumbnail,
            creator=owner_str or self.creator,
            license=license_value,
            likes=_as_int(item.get("likes")),
            downloads=_as_int(item.get("downloads")),
            tags=tags,
        )

    def _files_from_paths(self, owner: str, name: str, paths: list[str]) -> list[SourceFile]:
        files: list[SourceFile] = []
        seen_urls: set[str] = set()
        for rel_path in paths:
            url = _raw_file_url(owner, name, rel_path)
            if url in seen_urls:
                continue
            seen_urls.add(url)
            filename = rel_path.rsplit("/", 1)[-1] or "model"
            files.append(
                SourceFile(
                    name=filename,
                    url=url,
                    size_bytes=None,
                    format=_format_from_filename(filename),
                )
            )
        return files

    def _extract_files(self, item: dict) -> list[SourceFile]:
        """Extract files only when the record exposes recognizable URLs."""
        source_files: list[SourceFile] = []
        raw_files = item.get("files")
        if isinstance(raw_files, list):
            for entry in raw_files:
                if isinstance(entry, str):
                    url = entry
                    entry_name = url.rsplit("/", 1)[-1] or "model"
                    size_bytes = None
                elif isinstance(entry, dict):
                    url = entry.get("url") or entry.get("download_url") or ""
                    if not isinstance(url, str) or not url:
                        continue
                    entry_name = entry.get("name") or url.rsplit("/", 1)[-1] or "model"
                    size_bytes = entry.get("size_bytes") or entry.get("size")
                else:
                    continue
                source_files.append(
                    SourceFile(
                        name=entry_name,
                        url=url,
                        size_bytes=size_bytes,
                        format=_format_from_filename(entry_name),
                    )
                )

        if not source_files:
            download_url = item.get("download_url")
            if isinstance(download_url, str) and download_url:
                base_name = download_url.rsplit("/", 1)[-1] or f"{item.get('name', 'model')}.zip"
                source_files.append(
                    SourceFile(
                        name=base_name,
                        url=download_url,
                        size_bytes=item.get("filesize") or None,
                        format=_format_from_filename(base_name),
                    )
                )
        return source_files
