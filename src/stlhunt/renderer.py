"""STL to PNG renderer using PyVista (headless)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np


def render_stl(
    stl_path: Path,
    output_path: Path,
    size: int = 512,
    angles: int = 3,
    background: str = "#2b2b2b",
) -> list[Path]:
    """
    Render an STL file to one or more PNG images from isometric view angles.

    Args:
        stl_path: Path to the input STL file.
        output_path: Base output PNG path.
        size: Image width and height in pixels.
        angles: Number of views to render (1=isometric only, 3=isometric+xy+xz, N=evenly spaced).
        background: Background color as a hex string (e.g. "#2b2b2b").

    Returns:
        List of output PNG paths (one per angle when angles > 1).
    """
    import pyvista as pv

    # Load mesh
    mesh = pv.read(str(stl_path))

    # Center the mesh at the origin
    mesh = mesh.translate(-np.array(mesh.center), inplace=False)

    # Build list of camera positions.
    # PyVista accepts "iso", "xy", "xz", "yz", "yx", "zx", "zy" as string shortcuts.
    if angles == 1:
        camera_positions: list = ["iso"]
    elif angles == 3:
        camera_positions = ["iso", "xy", "xz"]
    else:
        camera_positions = _generate_camera_positions(angles)

    output_paths: list[Path] = []

    for i, cam_pos in enumerate(camera_positions):
        plotter = pv.Plotter(off_screen=True, window_size=[size, size])
        plotter.set_background(background)
        plotter.add_mesh(
            mesh,
            color="#c0c0c0",
            smooth_shading=True,
            specular=0.5,
            diffuse=0.8,
            ambient=0.2,
        )

        plotter.camera_position = cam_pos
        plotter.reset_camera()

        # Single angle: write directly to output_path.
        # Multiple angles: append _00, _01, … suffix before the extension.
        if len(camera_positions) == 1:
            out = output_path
        else:
            stem = output_path.stem
            suffix = output_path.suffix or ".png"
            out = output_path.parent / f"{stem}_{i:02d}{suffix}"

        out.parent.mkdir(parents=True, exist_ok=True)
        plotter.screenshot(str(out))
        plotter.close()
        output_paths.append(out)

    return output_paths


def _generate_camera_positions(n: int) -> list[list[tuple[float, float, float]]]:
    """Generate *n* evenly-spaced camera positions around the object.

    Each entry is a PyVista camera_position triplet:
    ``[(eye_x, eye_y, eye_z), (focus_x, focus_y, focus_z), (up_x, up_y, up_z)]``.
    """
    positions = []
    for i in range(n):
        angle = 2 * math.pi * i / n
        r = 3.0  # radial distance multiplier
        x = r * math.cos(angle)
        y = r * math.sin(angle)
        z = 1.5
        positions.append([(x, y, z), (0, 0, 0), (0, 0, 1)])
    return positions
