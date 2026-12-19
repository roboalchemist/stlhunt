"""Abstract base class for 3D printing source adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from stlhunt.http_client import HTTPClient
from stlhunt.models import ModelDetail, SearchResult, SourceName


class Source(ABC):
    """Abstract base for a 3D printing file source."""

    name: SourceName
    #: Natural website page size for one search page (the max page-size
    #: option when a site offers a dropdown, or the server's default/max).
    default_page_size: int = 20
    #: Hard maximum page size accepted by the server, if different.
    max_page_size: int | None = None

    def resolve_limit(self, limit: int | None) -> int:
        """Resolve an explicit limit or fall back to the source's natural page size."""
        if limit is None:
            return self.default_page_size
        return max(0, int(limit))

    def request_page_size(self, limit: int | None) -> int:
        """Page size to request from the remote source (natural, capped by server max)."""
        resolved = self.resolve_limit(limit)
        ceiling = self.max_page_size or self.default_page_size
        return max(1, min(resolved, ceiling))

    @abstractmethod
    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search for models matching query."""
        ...

    @abstractmethod
    async def get(self, model_id: str) -> ModelDetail:
        """Get full model details by ID."""
        ...

    async def is_available(self) -> bool:
        """Check if API key/credentials are configured. Override in subclass."""
        return True

    async def download_files(self, model: ModelDetail, dest_dir: Path) -> list[Path]:
        """Download all files for a model into dest_dir.

        Uses HTTPClient internally. Returns list of downloaded file paths.
        """
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        paths: list[Path] = []
        async with HTTPClient() as client:
            for f in model.files:
                dest = dest_dir / f.name
                downloaded = await client.download_file(f.url, dest)
                paths.append(downloaded)
        return paths
