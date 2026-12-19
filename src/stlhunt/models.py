"""Data models for stlhunt."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel


class FileFormat(str, Enum):
    STL = "stl"
    OBJ = "obj"
    STEP = "step"
    THREE_MF = "3mf"
    PLY = "ply"
    OTHER = "other"


class SourceName(str, Enum):
    THINGIVERSE = "thingiverse"
    PRINTABLES = "printables"
    MYMINIFACTORY = "mmf"
    CULTS3D = "cults3d"
    THANGS = "thangs"
    PINSHAPE = "pinshape"
    FAB = "fab"
    MAKERWORLD = "makerworld"
    MAKERONLINE = "makeronline"
    CGTRADER = "cgtrader"
    NIH3D = "nih3d"
    GRABCAD = "grabcad"
    NASA3D = "nasa3d"
    SMITHSONIAN = "smithsonian"
    # Open bulk-prefetch repositories (public, redistributable libraries)
    FREECAD = "freecad"
    SPARKFUN = "sparkfun"
    PRUSA = "prusa"
    MUJOCO = "mujoco"
    VORON = "voron"
    KICAD = "kicad"
    GAZEBO = "gazebo"
    TRACEPARTS = "traceparts"
    CREALITYCLOUD = "crealitycloud"
    YOUMAGINE = "youmagine"
    THREEDING = "threeding"
    TURBOSQUID = "turbosquid"
    WAREHOUSE3D = "3dwarehouse"
    TINKERCAD = "tinkercad"
    CNCKING = "cncking"


class SourceFile(BaseModel):
    name: str
    url: str
    size_bytes: int | None = None
    format: FileFormat = FileFormat.OTHER


class SearchResult(BaseModel):
    id: str
    source: SourceName
    title: str
    description: str | None = None
    url: str
    thumbnail_url: str | None = None
    creator: str | None = None
    license: str | None = None
    likes: int = 0
    downloads: int = 0
    created_at: datetime | None = None
    tags: list[str] = []
    # Pricing metadata (None when the source does not report price info)
    price: float | None = None
    currency: str | None = None
    is_free: bool | None = None
    open_priced: bool = False

    def source_id(self) -> str:
        """Return 'source:id' format for CLI use."""
        return f"{self.source.value}:{self.id}"


class ModelDetail(SearchResult):
    files: list[SourceFile] = []
    images: list[str] = []  # image URLs
    categories: list[str] = []
    softwares: list[str] = []
    comments: list[dict] = []
    related_models: list[dict] = []
    metadata: dict = {}
