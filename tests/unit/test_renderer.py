"""Unit tests for stlhunt renderer module and the `stlhunt render` CLI command."""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from stlhunt.main import app
from tests.helpers import combined_output

runner = CliRunner()

# ---------------------------------------------------------------------------
# Minimal ASCII STL for integration / smoke tests
# ---------------------------------------------------------------------------

MINIMAL_STL = """\
solid cube
  facet normal 0 0 -1
    outer loop
      vertex 0 0 0
      vertex 1 0 0
      vertex 1 1 0
    endloop
  endfacet
  facet normal 0 0 -1
    outer loop
      vertex 0 0 0
      vertex 1 1 0
      vertex 0 1 0
    endloop
  endfacet
  facet normal 0 0 1
    outer loop
      vertex 0 0 1
      vertex 1 1 1
      vertex 1 0 1
    endloop
  endfacet
  facet normal 0 0 1
    outer loop
      vertex 0 0 1
      vertex 0 1 1
      vertex 1 1 1
    endloop
  endfacet
  facet normal 0 -1 0
    outer loop
      vertex 0 0 0
      vertex 1 0 1
      vertex 1 0 0
    endloop
  endfacet
  facet normal 0 -1 0
    outer loop
      vertex 0 0 0
      vertex 0 0 1
      vertex 1 0 1
    endloop
  endfacet
  facet normal 1 0 0
    outer loop
      vertex 1 0 0
      vertex 1 1 1
      vertex 1 1 0
    endloop
  endfacet
  facet normal 1 0 0
    outer loop
      vertex 1 0 0
      vertex 1 0 1
      vertex 1 1 1
    endloop
  endfacet
  facet normal 0 1 0
    outer loop
      vertex 0 1 0
      vertex 1 1 0
      vertex 1 1 1
    endloop
  endfacet
  facet normal 0 1 0
    outer loop
      vertex 0 1 0
      vertex 1 1 1
      vertex 0 1 1
    endloop
  endfacet
  facet normal -1 0 0
    outer loop
      vertex 0 0 0
      vertex 0 1 0
      vertex 0 1 1
    endloop
  endfacet
  facet normal -1 0 0
    outer loop
      vertex 0 0 0
      vertex 0 1 1
      vertex 0 0 1
    endloop
  endfacet
endsolid cube
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _has_pyvista() -> bool:
    """Return True when PyVista can render headlessly in this environment.

    Importing PyVista is not enough: on headless Linux (CI) the default VTK
    build has no GL context and ``plotter.screenshot`` segfaults. Only run the
    real-render integration test when a display/OSMesa-capable VTK is present.
    """
    if importlib.util.find_spec("pyvista") is None:
        return False
    if sys.platform == "linux" and not (
        os.environ.get("DISPLAY") or os.environ.get("PYVISTA_OFF_SCREEN")
    ):
        return False
    try:
        import pyvista as pv

        plotter = pv.Plotter(off_screen=True)
        plotter.close()
    except Exception:
        return False
    return True


def _make_fake_render_stl(output_paths_override: list[Path] | None = None):
    """Return a mock replacement for render_stl that creates real (empty) PNG files."""

    def _fake(
        stl_path: Path,
        output_path: Path,
        *,
        size: int = 512,
        angles: int = 1,
        background: str = "#2b2b2b",
    ) -> list[Path]:
        if output_paths_override is not None:
            paths = output_paths_override
        elif angles == 1:
            paths = [output_path]
        else:
            stem = output_path.stem
            suffix = output_path.suffix or ".png"
            paths = [output_path.parent / f"{stem}_{i:02d}{suffix}" for i in range(angles)]

        for p in paths:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\x89PNG\r\n" + b"\x00" * 50)  # minimal fake PNG bytes
        return paths

    return _fake


# ---------------------------------------------------------------------------
# CLI: file-not-found exits 1
# ---------------------------------------------------------------------------


def test_render_file_not_found_exits_1(tmp_path: Path) -> None:
    """render exits 1 when the STL file does not exist."""
    result = runner.invoke(app, ["render", str(tmp_path / "nonexistent.stl")])
    assert result.exit_code == 1
    combined = combined_output(result)
    assert "not found" in combined.lower() or "File not found" in combined


# ---------------------------------------------------------------------------
# CLI: default output path (same dir as STL, .png extension)
# ---------------------------------------------------------------------------


def test_render_default_output_path(tmp_path: Path) -> None:
    """render uses <stl_name>.png as the default output path."""
    stl = tmp_path / "mymodel.stl"
    stl.write_text(MINIMAL_STL)

    with patch("stlhunt.renderer.render_stl", side_effect=_make_fake_render_stl()):
        result = runner.invoke(app, ["render", str(stl)])

    assert result.exit_code == 0
    assert "mymodel.png" in result.output


# ---------------------------------------------------------------------------
# CLI: explicit --output path respected
# ---------------------------------------------------------------------------


def test_render_explicit_output_path(tmp_path: Path) -> None:
    """render writes to the path given by --output."""
    stl = tmp_path / "widget.stl"
    stl.write_text(MINIMAL_STL)
    out = tmp_path / "renders" / "widget_render.png"

    with patch("stlhunt.renderer.render_stl", side_effect=_make_fake_render_stl([out])) as mock_fn:
        result = runner.invoke(app, ["render", str(stl), "--output", str(out)])

    assert result.exit_code == 0
    mock_fn.assert_called_once()
    call_args = mock_fn.call_args
    assert (
        call_args[0][1] == out
        or call_args.kwargs.get("output_path") == out
        or str(out) in str(call_args)
    )


# ---------------------------------------------------------------------------
# CLI: angles=1 produces a single output path
# ---------------------------------------------------------------------------


def test_render_angles_1_single_output(tmp_path: Path) -> None:
    """angles=1 (default) produces exactly one rendered file."""
    stl = tmp_path / "part.stl"
    stl.write_text(MINIMAL_STL)

    captured_calls: list[dict] = []

    def _spy(stl_path: Path, output_path: Path, **kwargs):
        captured_calls.append({"angles": kwargs.get("angles", 1)})
        paths = [output_path]
        for p in paths:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\x89PNG" + b"\x00" * 20)
        return paths

    with patch("stlhunt.renderer.render_stl", side_effect=_spy):
        result = runner.invoke(app, ["render", str(stl), "--angles", "1"])

    assert result.exit_code == 0
    assert captured_calls[0]["angles"] == 1
    assert result.output.count("Rendered:") == 1


# ---------------------------------------------------------------------------
# CLI: angles=3 generates paths with _00, _01, _02 suffixes
# ---------------------------------------------------------------------------


def test_render_angles_3_triple_output(tmp_path: Path) -> None:
    """angles=3 produces three rendered files with _00/_01/_02 suffixes."""
    stl = tmp_path / "part.stl"
    stl.write_text(MINIMAL_STL)

    def _fake_3(stl_path: Path, output_path: Path, **kwargs):
        stem = output_path.stem
        suffix = output_path.suffix or ".png"
        paths = [output_path.parent / f"{stem}_{i:02d}{suffix}" for i in range(3)]
        for p in paths:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\x89PNG" + b"\x00" * 20)
        return paths

    with patch("stlhunt.renderer.render_stl", side_effect=_fake_3):
        result = runner.invoke(app, ["render", str(stl), "--angles", "3"])

    assert result.exit_code == 0
    assert result.output.count("Rendered:") == 3
    assert "_00.png" in result.output
    assert "_01.png" in result.output
    assert "_02.png" in result.output


# ---------------------------------------------------------------------------
# CLI: --size is forwarded to render_stl
# ---------------------------------------------------------------------------


def test_render_size_forwarded(tmp_path: Path) -> None:
    """--size option is passed through to render_stl."""
    stl = tmp_path / "part.stl"
    stl.write_text(MINIMAL_STL)

    captured: list[int] = []

    def _spy(stl_path: Path, output_path: Path, **kwargs):
        captured.append(kwargs.get("size", -1))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"\x89PNG" + b"\x00" * 20)
        return [output_path]

    with patch("stlhunt.renderer.render_stl", side_effect=_spy):
        result = runner.invoke(app, ["render", str(stl), "--size", "1024"])

    assert result.exit_code == 0
    assert captured[0] == 1024


# ---------------------------------------------------------------------------
# CLI: JSON output format
# ---------------------------------------------------------------------------


def test_render_json_format(tmp_path: Path) -> None:
    """--format json outputs valid JSON with 'rendered' key."""
    stl = tmp_path / "model.stl"
    stl.write_text(MINIMAL_STL)

    with patch("stlhunt.renderer.render_stl", side_effect=_make_fake_render_stl()):
        result = runner.invoke(app, ["render", str(stl), "--format", "json"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "rendered" in data
    assert isinstance(data["rendered"], list)
    assert len(data["rendered"]) == 1


# ---------------------------------------------------------------------------
# CLI: ImportError from pyvista exits 1 with helpful message
# ---------------------------------------------------------------------------


def test_render_import_error_exits_3(tmp_path: Path) -> None:
    """render exits 3 with a pip install hint when pyvista is missing."""
    stl = tmp_path / "part.stl"
    stl.write_text(MINIMAL_STL)

    def _raise_import(*args, **kwargs):
        raise ImportError("No module named 'pyvista'")

    with patch("stlhunt.renderer.render_stl", side_effect=_raise_import):
        result = runner.invoke(app, ["render", str(stl)])

    assert result.exit_code == 3
    combined = combined_output(result)
    assert "pyvista" in combined.lower()


# ---------------------------------------------------------------------------
# CLI: generic exception exits 1
# ---------------------------------------------------------------------------


def test_render_generic_exception_exits_1(tmp_path: Path) -> None:
    """render exits 1 and prints the error message on unexpected exceptions."""
    stl = tmp_path / "bad.stl"
    stl.write_text(MINIMAL_STL)

    def _raise(*args, **kwargs):
        raise RuntimeError("mesh is degenerate")

    with patch("stlhunt.renderer.render_stl", side_effect=_raise):
        result = runner.invoke(app, ["render", str(stl)])

    assert result.exit_code == 1
    combined = combined_output(result)
    assert "Render failed" in combined or "mesh is degenerate" in combined


# ---------------------------------------------------------------------------
# CLI: --help exits 0 and documents key options
# ---------------------------------------------------------------------------


def test_render_help_exits_0() -> None:
    """stlhunt render --help exits 0."""
    result = runner.invoke(app, ["render", "--help"])
    assert result.exit_code == 0


def test_render_help_documents_options() -> None:
    """stlhunt render --help mentions key flags."""
    result = runner.invoke(app, ["render", "--help"])
    assert "--size" in result.output
    assert "--angles" in result.output or "-a" in result.output
    assert "--output" in result.output or "-o" in result.output


# ---------------------------------------------------------------------------
# renderer module: _generate_camera_positions
# ---------------------------------------------------------------------------


def test_generate_camera_positions_count() -> None:
    """_generate_camera_positions returns exactly n entries."""
    from stlhunt.renderer import _generate_camera_positions

    for n in [1, 4, 8, 12]:
        positions = _generate_camera_positions(n)
        assert len(positions) == n


def test_generate_camera_positions_structure() -> None:
    """Each generated position is a 3-element list of 3-tuples."""
    from stlhunt.renderer import _generate_camera_positions

    positions = _generate_camera_positions(4)
    for pos in positions:
        assert len(pos) == 3
        for coord in pos:
            assert len(coord) == 3


# ---------------------------------------------------------------------------
# renderer module: render_stl — angles=1 returns single path
# ---------------------------------------------------------------------------


def test_render_stl_angles_1_returns_single_path(tmp_path: Path) -> None:
    """render_stl with angles=1 returns a list with exactly one path."""
    stl = tmp_path / "cube.stl"
    out = tmp_path / "cube.png"
    stl.write_text(MINIMAL_STL)

    mock_mesh = MagicMock()
    mock_mesh.center = [0.0, 0.0, 0.0]

    def _fake_translate(offset, inplace=False):
        return mock_mesh

    mock_mesh.translate = _fake_translate

    mock_plotter_instance = MagicMock()
    mock_plotter_instance.__enter__ = MagicMock(return_value=mock_plotter_instance)
    mock_plotter_instance.__exit__ = MagicMock(return_value=False)

    def _fake_screenshot(path, *args, **kwargs):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"\x89PNG" + b"\x00" * 20)

    mock_plotter_instance.screenshot = _fake_screenshot

    import sys
    import types

    pv_mod = types.ModuleType("pyvista")
    pv_mod.read = MagicMock(return_value=mock_mesh)
    pv_mod.Plotter = MagicMock(return_value=mock_plotter_instance)

    with patch.dict(sys.modules, {"pyvista": pv_mod}):
        from stlhunt import renderer as _renderer

        paths = _renderer.render_stl(stl, out, angles=1)

    assert len(paths) == 1
    assert paths[0] == out


# ---------------------------------------------------------------------------
# renderer module: render_stl — angles=3 returns three paths with suffixes
# ---------------------------------------------------------------------------


def test_render_stl_angles_3_returns_three_paths(tmp_path: Path) -> None:
    """render_stl with angles=3 returns three paths with _00/_01/_02 suffixes."""
    stl = tmp_path / "cube.stl"
    out = tmp_path / "cube.png"
    stl.write_text(MINIMAL_STL)

    mock_mesh = MagicMock()
    mock_mesh.center = [0.0, 0.0, 0.0]
    mock_mesh.translate = MagicMock(return_value=mock_mesh)

    mock_plotter_instance = MagicMock()

    def _fake_screenshot(path, *args, **kwargs):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"\x89PNG" + b"\x00" * 20)

    mock_plotter_instance.screenshot = _fake_screenshot

    import sys
    import types

    pv_mod = types.ModuleType("pyvista")
    pv_mod.read = MagicMock(return_value=mock_mesh)
    pv_mod.Plotter = MagicMock(return_value=mock_plotter_instance)

    with patch.dict(sys.modules, {"pyvista": pv_mod}):
        from stlhunt import renderer as _renderer

        paths = _renderer.render_stl(stl, out, angles=3)

    assert len(paths) == 3
    names = [p.name for p in paths]
    assert "cube_00.png" in names
    assert "cube_01.png" in names
    assert "cube_02.png" in names


# ---------------------------------------------------------------------------
# Integration test — skipped when PyVista is unavailable
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _has_pyvista(),
    reason="PyVista not available in this environment",
)
def test_render_stl_integration(tmp_path: Path) -> None:
    """Integration: render_stl produces a real PNG file from a minimal STL."""
    from stlhunt.renderer import render_stl

    stl = tmp_path / "cube.stl"
    stl.write_text(MINIMAL_STL)
    out = tmp_path / "cube.png"

    paths = render_stl(stl, out, size=64, angles=1)

    assert len(paths) == 1
    assert paths[0].exists()
    assert paths[0].stat().st_size > 0
