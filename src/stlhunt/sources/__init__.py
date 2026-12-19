"""Source implementations for 3D printing platforms."""

from stlhunt.models import SourceName
from stlhunt.sources.base import Source
from stlhunt.sources.cgtrader import CGTraderSource
from stlhunt.sources.cncking import CNCKingSource
from stlhunt.sources.creality_cloud import CrealityCloudSource
from stlhunt.sources.cults3d import Cults3DSource
from stlhunt.sources.fab import FabSource
from stlhunt.sources.freecad import FreeCADLibrarySource
from stlhunt.sources.gazebo import GazeboFuelSource
from stlhunt.sources.grabcad import GrabCADSource
from stlhunt.sources.kicad import KiCadSource
from stlhunt.sources.makeronline import MakeronlineSource
from stlhunt.sources.makerworld import MakerworldSource
from stlhunt.sources.mujoco import MuJoCoMenagerieSource
from stlhunt.sources.myminifactory import MyMiniFactorySource
from stlhunt.sources.nasa3d import NASA3DSource
from stlhunt.sources.nih3d import NIH3DSource
from stlhunt.sources.pinshape import PinshapeSource
from stlhunt.sources.printables import PrintablesSource
from stlhunt.sources.prusa import PrusaSource
from stlhunt.sources.smithsonian import SmithsonianSource
from stlhunt.sources.sparkfun import SparkFunSource
from stlhunt.sources.thangs import ThangsSource
from stlhunt.sources.thingiverse import ThingiverseSource
from stlhunt.sources.threeding import ThreedingSource
from stlhunt.sources.tinkercad import TinkercadSource
from stlhunt.sources.traceparts import TracePartsSource
from stlhunt.sources.turbosquid import TurboSquidSource
from stlhunt.sources.voron import VoronSource
from stlhunt.sources.warehouse3d import Warehouse3DSource
from stlhunt.sources.youmagine import YouMagineSource

# Registry — all sources implemented
SOURCES: dict[SourceName, type[Source]] = {
    SourceName.MYMINIFACTORY: MyMiniFactorySource,
    SourceName.CULTS3D: Cults3DSource,
    SourceName.THINGIVERSE: ThingiverseSource,
    SourceName.PRINTABLES: PrintablesSource,
    SourceName.THANGS: ThangsSource,
    SourceName.PINSHAPE: PinshapeSource,
    SourceName.FAB: FabSource,
    SourceName.MAKERWORLD: MakerworldSource,
    SourceName.MAKERONLINE: MakeronlineSource,
    SourceName.CGTRADER: CGTraderSource,
    SourceName.NIH3D: NIH3DSource,
    SourceName.GRABCAD: GrabCADSource,
    SourceName.NASA3D: NASA3DSource,
    SourceName.SMITHSONIAN: SmithsonianSource,
    SourceName.FREECAD: FreeCADLibrarySource,
    SourceName.SPARKFUN: SparkFunSource,
    SourceName.PRUSA: PrusaSource,
    SourceName.MUJOCO: MuJoCoMenagerieSource,
    SourceName.VORON: VoronSource,
    SourceName.KICAD: KiCadSource,
    SourceName.GAZEBO: GazeboFuelSource,
    SourceName.TRACEPARTS: TracePartsSource,
    SourceName.CREALITYCLOUD: CrealityCloudSource,
    SourceName.YOUMAGINE: YouMagineSource,
    SourceName.THREEDING: ThreedingSource,
    SourceName.TURBOSQUID: TurboSquidSource,
    SourceName.WAREHOUSE3D: Warehouse3DSource,
    SourceName.TINKERCAD: TinkercadSource,
    SourceName.CNCKING: CNCKingSource,
}


# Heavy open-access library repos: searchable explicitly (--source <name> or
# --source open) but excluded from the default "all" fan-out because several
# (KiCad packages3D, FreeCAD-library, Voron, ...) require fetching large trees.
OPEN_LIBRARY_SOURCES: frozenset[SourceName] = frozenset(
    {
        SourceName.FREECAD,
        SourceName.SPARKFUN,
        SourceName.PRUSA,
        SourceName.MUJOCO,
        SourceName.VORON,
        SourceName.KICAD,
        SourceName.GAZEBO,
    }
)


def get_source(name: SourceName) -> Source | None:
    cls = SOURCES.get(name)
    return cls() if cls else None


def get_available_sources() -> list[Source]:
    """Return sources with credentials configured."""
    return [cls() for cls in SOURCES.values()]


__all__ = [
    "OPEN_LIBRARY_SOURCES",
    "SOURCES",
    "Source",
    "get_available_sources",
    "get_source",
]
