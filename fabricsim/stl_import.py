"""Turn an STL of the print into a pattern the simulator understands.

Assumptions:
* The STL is the resin printed on top of the fabric, in mm, modeled in as-printed coordinates
  (the fabric is stretched on the bed while printing).
* The lowest point of the part is the fabric surface. "Up" is +Z unless told otherwise.

What comes out:
* the footprint of the print on the fabric (outline polygons, with holes),
* a height function: print thickness above the fabric at any (x, y), read from the top surface,
* a fabric outline (rectangle around the print with a margin, or a given size).
"""
import struct

import numpy as np
import shapely
from shapely.geometry import box
from shapely.ops import unary_union

UNITS = {"mm": 1.0, "cm": 10.0, "in": 25.4, "m": 1000.0}


class STLError(ValueError):
    pass


def read_stl(path_or_bytes):
    """Return triangles as an (n, 3, 3) array. Handles binary and ASCII STL."""
    data = path_or_bytes if isinstance(path_or_bytes, (bytes, bytearray)) else open(path_or_bytes, "rb").read()
    if len(data) >= 84:
        n = struct.unpack("<I", data[80:84])[0]
        if 84 + 50 * n == len(data) and n > 0:
            rec = np.frombuffer(data, dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]), count=n, offset=84)
            return rec["v"].reshape(-1, 3, 3).astype(float)
    text = data.decode("utf-8", errors="ignore")
    if "vertex" not in text:
        raise STLError("This does not look like an STL file (no triangles found).")
    vals = [list(map(float, line.split()[1:4])) for line in text.splitlines() if line.strip().startswith("vertex")]
    if len(vals) % 3 or not vals:
        raise STLError("The ASCII STL file is incomplete.")
    return np.array(vals).reshape(-1, 3, 3)


def orient(tris, up="z", units="mm"):
    """Rotate so the chosen axis points up (+Z) and convert to mm."""
    t = tris * UNITS[units]
    up = up.lower()
    if up in ("z", "+z"):
        pass
    elif up == "-z":
        t = t * np.array([1, -1, -1])
    elif up in ("y", "+y"):
        t = t[..., [0, 2, 1]] * np.array([1, -1, 1])
    elif up == "-y":
        t = t[..., [0, 2, 1]] * np.array([1, 1, -1])
    elif up in ("x", "+x"):
        t = t[..., [1, 2, 0]]
    elif up == "-x":
        t = t[..., [1, 2, 0]] * np.array([1, -1, -1])
    else:
        raise STLError(f"Unknown up axis: {up}")
    return t


class PrintModel:
    """The print, read from an STL: footprint polygons and a height function."""

    def __init__(self, tris, min_height=0.05):
        if len(tris) == 0:
            raise STLError("The STL file has no triangles.")
        self.z0 = tris[..., 2].min()
        center = (tris[..., :2].reshape(-1, 2).min(0) + tris[..., :2].reshape(-1, 2).max(0)) / 2
        self.offset = np.array([center[0], center[1], self.z0])
        t = tris - self.offset  # centered, fabric surface at z = 0
        self.max_height = t[..., 2].max()
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        area2 = np.linalg.norm(n, axis=1)
        ok = area2 > 1e-12
        nz = np.zeros(len(t)); nz[ok] = n[ok, 2] / area2[ok]
        # upward-facing triangles form the top surface seen from above
        up = ok & (nz > 0.02)
        if not np.any(up):
            raise STLError("No upward-facing surfaces found. Check the up axis setting.")
        self.top = t[up]
        polys = shapely.polygons(self.top[:, :, :2])
        polys = polys[shapely.area(polys) > 1e-10]
        self.tree = shapely.STRtree(polys)
        fp = unary_union(polys)
        # close hairline gaps between triangles, drop slivers, simplify outline a little
        fp = fp.buffer(0.02, join_style=2).buffer(-0.02, join_style=2).simplify(0.02)
        parts = [g for g in getattr(fp, "geoms", [fp]) if g.area > 0.2]
        self.footprint = unary_union(parts)
        self.min_height = min_height
        self.n_triangles = len(t)

    def height(self, xy):
        """Print thickness above the fabric at points xy (n, 2). Zero where there is no print."""
        xy = np.asarray(xy, float)
        h = np.zeros(len(xy))
        if len(xy) == 0:
            return h
        pi, ti = self.tree.query(shapely.points(xy), predicate="intersects")
        if len(pi) == 0:
            return h
        T = self.top[ti]
        p = xy[pi]
        # barycentric interpolation of z on each candidate triangle
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        v0, v1, v2 = b[:, :2] - a[:, :2], c[:, :2] - a[:, :2], p - a[:, :2]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        den[np.abs(den) < 1e-15] = 1e-15
        w1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        w2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        z = a[:, 2] + w1 * (b[:, 2] - a[:, 2]) + w2 * (c[:, 2] - a[:, 2])
        np.maximum.at(h, pi, z)
        h[h < self.min_height] = 0
        return h

    def fabric_outline(self, margin=10.0, size=None):
        """Rectangle of fabric: either the print's bounding box plus a margin, or a given (width, height)."""
        x0, y0, x1, y1 = self.footprint.bounds
        if size:
            w, hgt = size
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            return box(cx - w / 2, cy - hgt / 2, cx + w / 2, cy + hgt / 2)
        return box(x0 - margin, y0 - margin, x1 + margin, y1 + margin)

    def pattern(self, material="agilus", margin=10.0, size=None):
        outline = self.fabric_outline(margin, size)
        return dict(outline=outline, prints=[(self.footprint.intersection(outline), material, self.height)])

    def info(self):
        x0, y0, x1, y1 = self.footprint.bounds
        return dict(triangles=int(self.n_triangles), print_width=round(x1 - x0, 2), print_depth=round(y1 - y0, 2),
                    max_height=round(float(self.max_height), 3), footprint_area=round(self.footprint.area, 1))


def mesh_size_for(outline, target_faces):
    """Triangle edge length that gives roughly target_faces triangles over the fabric."""
    h = np.sqrt(4 * outline.area / (np.sqrt(3) * target_faces))
    return float(np.clip(h, 0.4, 6.0))
