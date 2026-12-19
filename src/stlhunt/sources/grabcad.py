"""GrabCAD source — community JSON API with authenticated downloads.

The GrabCAD community API is undocumented but works without authentication for
search and basic detail lookups.  Full ``?extended=true`` details (comments,
categories, tags, related models) and downloads require a logged-in session
cookie ``_grabcad_session`` saved as ``grabcad_session_cookie`` (or
``STLHUNT_GRABCAD_SESSION_COOKIE``).  Obtain it with ``tools/grabcad_login.py``
and import via ``stlhunt auth import-state grabcad <state.json>``.

API:
    GET /community/api/v1/models?q=<query>&page=<n>&sort=popular
    GET /community/api/v1/models/<slug>[?extended=true]
    GET /community/api/v1/models/<slug>/files
    GET /community/api/v1/models/<slug>/files/download?cadid=<secure_id>
        -> {"url": "https://grabcad.com/cads/files/.../original.<ext>"}

Model page: https://grabcad.com/library/<slug>
"""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
import urllib.parse
import zipfile
from pathlib import Path

import httpx

from stlhunt.config import get_config
from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

API_BASE = "https://grabcad.com/community/api/v1"
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://grabcad.com/",
    "Origin": "https://grabcad.com",
}

_FMT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}

_IMAGE_EXTS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
    ".jfif",
}

_AUTH_HINT = (
    "GrabCAD login session required for downloads/full details. "
    "Run `python tools/grabcad_login.py --op-item <uuid> --vault <vault>`, then "
    "`stlhunt auth import-state grabcad <state.json>`."
)


def _model_url(slug: str) -> str:
    """Return the canonical GrabCAD library page URL for a model slug."""
    return f"https://grabcad.com/library/{slug}"


def _extract_tags(softwares: list[dict] | None) -> list[str]:
    """Extract software names from the softwares array."""
    if not softwares:
        return []
    return [s["name"] for s in softwares if isinstance(s, dict) and s.get("name")]


def _named_tags(items: list | None) -> list[str]:
    """Extract names from API tag/category objects."""
    if not items:
        return []
    names: list[str] = []
    for item in items:
        if isinstance(item, dict) and item.get("name"):
            names.append(str(item["name"]))
        elif isinstance(item, str):
            names.append(item)
    return names


def _make_headers(session_cookie: str | None) -> dict[str, str]:
    """Build request headers, optionally including the GrabCAD session cookie."""
    headers = dict(_HEADERS)
    if session_cookie:
        headers["Cookie"] = f"_grabcad_session={session_cookie}"
    return headers


def _slug_from_id(model_id: str) -> str:
    """Accept a slug, a grabcad:<slug> ref, or a library URL."""
    value = model_id.strip()
    if value.startswith("grabcad:"):
        value = value[len("grabcad:") :]
    if "grabcad.com/library/" in value:
        value = value.split("grabcad.com/library/", 1)[1]
    value = value.split("?", 1)[0].strip("/")
    if "/" in value:
        value = value.rsplit("/", 1)[-1]
    return urllib.parse.unquote(value)


def _strip_html(value: str | None) -> str | None:
    if value is None:
        return None
    text = re.sub(r"<[^>]+>", " ", value)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _parse_comments(comments: list | None, *, depth: int = 0) -> list[dict]:
    """Normalize GrabCAD comment objects into plain JSON-friendly dicts."""
    if not comments or depth > 3:
        return []
    parsed: list[dict] = []
    for c in comments:
        if not isinstance(c, dict):
            continue
        author = c.get("author") or {}
        text_parts: list[str] = []
        for part in c.get("comment") or []:
            if isinstance(part, dict):
                val = part.get("text") or part.get("value") or ""
                if val:
                    text_parts.append(_strip_html(str(val)) or "")
        body = " ".join(p for p in text_parts if p) or None
        parsed.append(
            {
                "id": c.get("id"),
                "parent_id": c.get("parent_id"),
                "author": author.get("name") if isinstance(author, dict) else None,
                "author_slug": (author.get("cached_slug") if isinstance(author, dict) else None),
                "created_at": c.get("created_at"),
                "text": body,
                "replies": _parse_comments(c.get("replies"), depth=depth + 1),
            }
        )
    return parsed


def _parse_file_entries(files_data: dict | None, prefix: str = "") -> list[dict]:
    """Normalize the /files endpoint into downloadable file metadata."""
    parsed: list[dict] = []
    for f in (files_data or {}).get("files") or []:
        if not isinstance(f, dict) or not f.get("name"):
            continue
        name = str(f.get("name"))
        parsed.append(
            {
                "id": f.get("id"),
                "name": name,
                "path": f"{prefix}{name}",
                "extension": (f.get("extension") or "").lower(),
                "system": f.get("system"),
                "download_url": f.get("download_url"),
                "created_at": f.get("created_at"),
                "updated_at": f.get("updated_at"),
                "is_viewable": f.get("is_viewable"),
                "renderings": f.get("rendering_urls") or {},
            }
        )
    return parsed


def _safe_extract_zip(
    zip_path: Path,
    dest_dir: Path,
    *,
    include_files: bool = True,
    include_images: bool = True,
) -> list[Path]:
    """Extract a GrabCAD ZIP safely with optional image/CAD filtering."""
    dest_dir = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError(f"Unsafe path in GrabCAD archive: {info.filename!r}")
            suffix = Path(name).suffix.lower()
            is_image = suffix in _IMAGE_EXTS
            if is_image and not include_images:
                continue
            if not is_image and not include_files:
                continue
            target = (dest_dir / name).resolve()
            if not target.is_relative_to(dest_dir):
                raise ValueError(f"Unsafe path in GrabCAD archive: {info.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(target)
    return extracted


class GrabCADSource(Source):
    """Source adapter for GrabCAD (grabcad.com community API)."""

    name = SourceName.GRABCAD
    default_page_size = 100
    max_page_size = 100
    _allowed_page_sizes = (24, 48, 100)

    def __init__(self) -> None:
        cfg = get_config()
        self.session_cookie: str | None = getattr(cfg, "grabcad_session_cookie", None)
        self._detail_cache: dict[str, dict] = {}
        self._files_cache: dict[str, list[dict]] = {}

    async def is_available(self) -> bool:
        """Always available — no auth needed for search."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search GrabCAD for models matching *query*, paginating as needed."""
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        url = f"{API_BASE}/models"
        headers = _make_headers(self.session_cookie)
        results: list[SearchResult] = []
        page = 1
        requested_page_size = self.request_page_size(limit)
        page_size = next(
            (size for size in self._allowed_page_sizes if size >= requested_page_size),
            self._allowed_page_sizes[-1],
        )
        while len(results) < limit and page <= 20:
            params = {
                "q": query,
                "page": page,
                "per_page": page_size,
                "sort": "popular",
            }
            try:
                async with HTTPClient(headers=headers) as client:
                    data = await client.get(url, params=params)
            except httpx.HTTPStatusError as exc:
                logger.warning(
                    "GrabCAD search failed (HTTP %s): %s",
                    exc.response.status_code,
                    exc,
                )
                break
            except httpx.HTTPError as exc:
                logger.warning("GrabCAD search failed (HTTP error): %s", exc)
                break
            except Exception as exc:
                logger.warning("GrabCAD search failed (unexpected error): %s", exc)
                break

            try:
                models = data.get("models") or []
                total_entries = int(data.get("total_entries") or 0)
            except (AttributeError, TypeError, ValueError) as exc:
                logger.warning("GrabCAD search: unexpected response shape: %s", exc)
                break
            if not models:
                break

            for model in models:
                if len(results) >= limit:
                    break
                try:
                    slug = str(model["cached_slug"])
                    author = model.get("author") or {}
                    results.append(
                        SearchResult(
                            id=slug,
                            source=SourceName.GRABCAD,
                            title=model.get("name") or "",
                            url=_model_url(slug),
                            thumbnail_url=model.get("preview_image") or None,
                            creator=(author.get("name") if isinstance(author, dict) else None),
                            likes=model.get("likes_count") or 0,
                            downloads=model.get("downloads_count") or 0,
                            tags=_extract_tags(model.get("softwares")),
                        )
                    )
                except Exception as exc:
                    logger.warning(
                        "GrabCAD search: failed to parse model %s: %s",
                        model.get("cached_slug"),
                        exc,
                    )
            if len(models) < page_size:
                break
            if total_entries and page * page_size >= total_entries:
                break
            page += 1
        return results[:limit]

    async def _get_json(self, client: HTTPClient, url: str, params: dict | None = None) -> dict:
        return await client.get(url, params=params)

    async def _fetch_files(self, slug: str, headers: dict[str, str]) -> list[dict]:
        if not hasattr(self, "_files_cache"):
            self._files_cache = {}
        if slug in self._files_cache:
            return self._files_cache[slug]

        async def _fetch_folder(
            client: HTTPClient, folder_id: str | None, prefix: str, depth: int
        ) -> list[dict]:
            if depth > 6:
                return []
            params = {"folder_id": folder_id} if folder_id else None
            data = await self._get_json(client, f"{API_BASE}/models/{slug}/files", params=params)
            if not isinstance(data, dict):
                return []
            collected = _parse_file_entries(data, prefix=prefix)
            for folder in data.get("folders") or []:
                if not isinstance(folder, dict) or folder.get("id") is None:
                    continue
                folder_name = str(folder.get("name") or "")
                child_prefix = f"{prefix}{folder_name}/" if folder_name else prefix
                collected.extend(
                    await _fetch_folder(client, str(folder["id"]), child_prefix, depth + 1)
                )
            return collected

        try:
            async with HTTPClient(headers=headers) as client:
                files = await _fetch_folder(client, None, "", 0)
        except Exception as exc:
            logger.debug("GrabCAD files lookup failed for %s: %s", slug, exc)
            return []
        self._files_cache[slug] = files
        return files

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details by slug (extended when available)."""
        slug = _slug_from_id(model_id)
        headers = _make_headers(self.session_cookie)
        url = f"{API_BASE}/models/{slug}"
        try:
            async with HTTPClient(headers=headers) as client:
                data = await client.get(url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError(f"GrabCAD model {slug!r} not found") from exc
            raise ValueError(f"GrabCAD get({slug!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"GrabCAD get({slug!r}) failed: {exc}") from exc

        if not data or not isinstance(data, dict):
            raise ValueError(f"GrabCAD get({slug!r}): unexpected response shape")

        slug = str(data.get("cached_slug") or slug)

        # Modern API responses expose updated_at; when logged in, enrich with
        # the extended payload (comments, categories, tags, related models).
        if self.session_cookie and data.get("updated_at"):
            try:
                async with HTTPClient(headers=headers) as client:
                    extended = await self._get_json(
                        client, f"{API_BASE}/models/{slug}", params={"extended": "true"}
                    )
                if isinstance(extended, dict) and extended:
                    data = extended
            except Exception as exc:
                logger.debug("GrabCAD extended lookup failed for %s: %s", slug, exc)

        if not hasattr(self, "_detail_cache"):
            self._detail_cache = {}
        self._detail_cache[slug] = data
        author = data.get("author") or {}
        creator = author.get("name") if isinstance(author, dict) else None

        archive_url: str | None = data.get("archive_url") or None
        files: list[SourceFile] = []
        if archive_url:
            files.append(SourceFile(name="archive.zip", url=archive_url, format=FileFormat.OTHER))

        file_entries: list[dict] = []
        if self.session_cookie and data.get("updated_at"):
            file_entries = await self._fetch_files(slug, headers)
        softwares = _extract_tags(data.get("softwares"))
        api_tags = _named_tags(data.get("tags"))
        categories = _named_tags(data.get("categories"))
        combined_tags: list[str] = []
        for tag in [*softwares, *api_tags, *categories]:
            if tag and tag not in combined_tags:
                combined_tags.append(tag)

        comments = _parse_comments(data.get("comments"))
        related: list[dict] = []
        for item in (data.get("member_models") or []) + (data.get("similar_models") or []):
            if isinstance(item, dict) and item.get("cached_slug"):
                slug_ref = str(item["cached_slug"])
                if all(r.get("id") != slug_ref for r in related):
                    related.append(
                        {
                            "id": slug_ref,
                            "title": item.get("name") or "",
                            "url": _model_url(slug_ref),
                            "thumbnail_url": item.get("preview_image"),
                        }
                    )

        thumbnail = data.get("preview_image") or None
        images = [thumbnail] if thumbnail else []
        description = data.get("raw_description") or _strip_html(data.get("description")) or None
        metadata = {
            "slug": slug,
            "archive_url": archive_url,
            "contentfiles_count": data.get("contentfiles_count", len(file_entries)),
            "comments_count": data.get("comments_count", len(comments)),
            "downloads_count": data.get("downloads_count") or 0,
            "likes_count": data.get("likes_count") or 0,
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
            "published": data.get("published"),
            "is_tainted": data.get("is_tainted"),
            "is_hidden": data.get("is_hidden"),
            "can_like": data.get("can_like"),
            "has_liked": data.get("has_liked"),
            "can_update": data.get("can_update"),
            "can_report": data.get("can_report"),
            "files": file_entries,
        }

        return ModelDetail(
            id=slug,
            source=SourceName.GRABCAD,
            title=data.get("name") or "",
            description=description,
            url=_model_url(slug),
            thumbnail_url=thumbnail,
            creator=creator,
            likes=data.get("likes_count") or 0,
            downloads=data.get("downloads_count") or 0,
            tags=combined_tags,
            files=files,
            images=images,
            categories=categories,
            softwares=softwares,
            comments=comments,
            related_models=related,
            metadata=metadata,
        )

    async def _resolve_url(self, client: HTTPClient, url: str) -> str:
        """Resolve a GrabCAD download wrapper JSON `{url: ...}` to a file URL."""
        resp = await client.get_response(url)
        ctype = resp.headers.get("content-type", "").lower()
        if "json" in ctype:
            try:
                payload = resp.json()
            except ValueError:
                return url
            if isinstance(payload, dict) and payload.get("url"):
                return str(payload["url"])
            if isinstance(payload, str) and payload:
                return payload
        return url

    async def _stream_download(self, client: HTTPClient, url: str, dest_path: Path) -> Path:
        return await client.download_file(url, dest_path)

    async def download_files(
        self,
        model: ModelDetail,
        dest_dir: Path,
        *,
        include_files: bool = True,
        include_images: bool = True,
    ) -> list[Path]:
        """Download a model archive (or individual files) with login session.

        ``archive_url`` is resolved through GrabCAD's JSON wrapper endpoint to a
        signed ``/cads/files/...`` URL and extracted safely.  Falls back to
        individual files from ``/models/<slug>/files`` when no archive exists.
        """
        if not self.session_cookie:
            raise RuntimeError(_AUTH_HINT)
        if not include_files and not include_images:
            return []

        slug = model.id
        headers = _make_headers(self.session_cookie)
        if not hasattr(self, "_detail_cache"):
            self._detail_cache = {}
        data = self._detail_cache.get(slug)
        archive_url = None
        if data:
            archive_url = data.get("archive_url")
        if not archive_url:
            for f in model.files:
                if f.name == "archive.zip" and f.url:
                    archive_url = f.url
                    break
        if not archive_url and data is None:
            # Fresh fetch may expose archive_url for logged-in sessions.
            try:
                async with HTTPClient(headers=headers) as client:
                    fresh = await client.get(f"{API_BASE}/models/{slug}")
                if isinstance(fresh, dict):
                    self._detail_cache[slug] = fresh
                    archive_url = fresh.get("archive_url")
            except Exception as exc:
                logger.debug("GrabCAD detail refetch failed for %s: %s", slug, exc)

        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        async with HTTPClient(headers=headers, timeout=300.0) as client:
            if archive_url:
                file_url = await self._resolve_url(client, archive_url)
                tmp_dir = Path(tempfile.mkdtemp(prefix="stlhunt-grabcad-"))
                zip_path = tmp_dir / f"{slug or 'model'}.zip"
                try:
                    await self._stream_download(client, file_url, zip_path)
                    if zipfile.is_zipfile(zip_path):
                        return _safe_extract_zip(
                            zip_path,
                            dest_dir,
                            include_files=include_files,
                            include_images=include_images,
                        )
                    # Not a ZIP — keep the downloaded file as-is.
                    out = dest_dir / (zip_path.name if zip_path.suffix else f"{slug}.zip")
                    shutil.move(str(zip_path), out)
                    return [out]
                finally:
                    shutil.rmtree(tmp_dir, ignore_errors=True)

            # Fallback: individual files.
            files_cache = getattr(self, "_files_cache", {})
            entries = files_cache.get(slug) or await self._fetch_files(slug, headers)
            paths: list[Path] = []
            for entry in entries:
                rel_path = str(entry.get("path") or entry.get("name") or "")
                name = Path(rel_path).name
                dl_url = entry.get("download_url")
                if not name or not dl_url:
                    continue
                is_image = Path(name).suffix.lower() in _IMAGE_EXTS
                if is_image and not include_images:
                    continue
                if not is_image and not include_files:
                    continue
                resolved = await self._resolve_url(client, str(dl_url))
                out_path = (dest_dir / rel_path).resolve()
                if not out_path.is_relative_to(dest_dir.resolve()):
                    continue
                await self._stream_download(client, resolved, out_path)
                paths.append(out_path)
            return paths
