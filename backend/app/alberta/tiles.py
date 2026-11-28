"""XYZ map tiles (256 px PNG, Web Mercator) of the 1 km grid layers, for Leaflet:

    L.tileLayer("http://localhost:8000/ab/tiles/ewfi/2024-07-22/{z}/{x}/{y}.png", {opacity: 0.7})

Cells outside Alberta, and cells with no value, are transparent.
"""
from __future__ import annotations

import io
from functools import lru_cache

import mercantile
import numpy as np
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.warp import reproject

from .grid import get_grid

# value -> colour stops; values below the first stop with "clear_below" are transparent
LAYERS = {
    "ewfi": {"title": "EWFI (effective fire weather index)", "units": "index",
             "stops": [(0, "#2c7bb6"), (2, "#abd9e9"), (5, "#ffffbf"), (10, "#fdae61"), (18, "#d7191c"), (30, "#67001f")]},
    "fwi": {"title": "Fire Weather Index (CWFIS)", "units": "index",
            "stops": [(0, "#2c7bb6"), (5, "#abd9e9"), (11, "#ffffbf"), (21, "#fdae61"), (33, "#d7191c"), (50, "#67001f")]},
    "fdr": {"title": "Fire danger class (CWFIS)", "units": "0 Low - 4 Extreme", "discrete": True,
            "stops": [(0, "#2c7bb6"), (1, "#7fbf7b"), (2, "#ffffbf"), (3, "#fdae61"), (4, "#d7191c")]},
    "burn_prob": {"title": "Burn likelihood (model)", "units": "0-1 relative",
                  "stops": [(0, "#ffffcc"), (0.3, "#fed976"), (0.5, "#fd8d3c"), (0.7, "#e31a1c"), (0.9, "#800026")]},
    # Same colours as the front end's warning badges: Advisory #fee08b at 35, Alert #fc8d59 at 60,
    # Order #d73027 at 80 (fire within 5 km), darker red at the fire itself.
    "risk": {"title": "Area risk (warning-weighted)", "units": "0-100",
             "stops": [(0, "#1a9850"), (20, "#a6d96a"), (35, "#fee08b"), (60, "#fc8d59"), (80, "#d73027"), (100, "#a50026")]},
    "hazard": {"title": "Area hazard", "units": "0-100",
               "stops": [(0, "#1a9850"), (15, "#a6d96a"), (30, "#ffffbf"), (45, "#fdae61"), (60, "#d73027"), (80, "#67001f")]},
    "exposure": {"title": "Exposure (people and hospitals within 10 km)", "units": "0-1", "static": True,
                 "stops": [(0, "#f7f4f9"), (0.3, "#d4b9da"), (0.6, "#df65b0"), (1, "#67001f")], "clear_below": 0.01},
    "flammability": {"title": "Vegetation flammability (FBP intensity)", "units": "0-1", "static": True,
                     "stops": [(0, "#f7fcf5"), (0.25, "#a1d99b"), (0.5, "#41ab5d"), (0.75, "#006d2c"), (1, "#00441b")]},
    "density": {"title": "Vegetation density", "units": "0-1", "static": True,
                "stops": [(0, "#f7fcf5"), (0.5, "#74c476"), (1, "#00441b")]},
    "water_prox": {"title": "Proximity to water", "units": "0-1", "static": True,
                   "stops": [(0, "#f7fbff"), (0.5, "#6baed6"), (1, "#08306b")], "clear_below": 0.01},
}
BLANK = None


def _hex(h: str):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def colorize(a: np.ndarray, spec: dict) -> np.ndarray:
    vals = np.array([s[0] for s in spec["stops"]], dtype=np.float32)
    cols = np.array([_hex(s[1]) for s in spec["stops"]], dtype=np.float32)
    rgba = np.zeros(a.shape + (4,), np.uint8)
    ok = np.isfinite(a)
    if "clear_below" in spec:
        ok &= a >= spec["clear_below"]
    if spec.get("clear_inf"):
        ok &= a <= vals[-1]
    v = np.clip(np.where(ok, a, vals[0]), vals[0], vals[-1])
    if spec.get("discrete"):
        idx = np.clip(np.searchsorted(vals, v, side="right") - 1, 0, len(vals) - 1)
        for ch in range(3):
            rgba[..., ch] = cols[idx, ch]
    else:
        for ch in range(3):
            rgba[..., ch] = np.interp(v, vals, cols[:, ch])
    rgba[..., 3] = np.where(ok, 255, 0)
    return rgba


def _png(rgba: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def blank() -> bytes:
    global BLANK
    if BLANK is None:
        BLANK = _png(np.zeros((256, 256, 4), np.uint8))
    return BLANK


def render(array: np.ndarray, layer: str, z: int, x: int, y: int) -> bytes:
    grid = get_grid()
    b = grid.meta["bounds_latlon"]
    tb = mercantile.bounds(x, y, z)
    if tb.east < b["lon_min"] or tb.west > b["lon_max"] or tb.north < b["lat_min"] or tb.south > b["lat_max"]:
        return blank()
    xy = mercantile.xy_bounds(x, y, z)
    dst = np.full((256, 256), np.nan, np.float32)
    src = np.where(grid.mask, array, np.nan).astype(np.float32)
    reproject(src, dst, src_transform=grid.transform, src_crs=grid.crs, src_nodata=np.nan,
              dst_transform=from_bounds(xy.left, xy.bottom, xy.right, xy.top, 256, 256),
              dst_crs="EPSG:3857", dst_nodata=np.nan, resampling=Resampling.nearest)
    if not np.isfinite(dst).any():
        return blank()
    return _png(colorize(dst, LAYERS[layer]))


@lru_cache(maxsize=4096)
def day_tile(layer: str, date: str, z: int, x: int, y: int) -> bytes:
    grid = get_grid()
    return render(grid.layer(layer, None if LAYERS[layer].get("static") else date), layer, z, x, y)


def legend(layer: str) -> dict:
    spec = LAYERS[layer]
    return {"layer": layer, "title": spec["title"], "units": spec["units"], "static": spec.get("static", False),
            "stops": [{"value": v, "color": c} for v, c in spec["stops"]],
            "discrete": spec.get("discrete", False)}
