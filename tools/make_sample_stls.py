"""Make a few sample STL files of resin prints (for testing the app). Writes to examples/."""
import math
import os
import struct
import sys

import numpy as np
import triangle as tr
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def extrude(poly, top_z):
    """Triangles of a solid: polygon footprint at z=0, top at z=top_z(x, y)."""
    polys = list(getattr(poly, "geoms", [poly]))
    tris = []
    for p in polys:
        rings = [p.exterior] + list(p.interiors)
        verts, segs = [], []
        for ring in rings:
            c = list(ring.coords)[:-1]
            s = len(verts)
            verts += c
            segs += [(s + i, s + (i + 1) % len(c)) for i in range(len(c))]
        holes = [list(h.representative_point().coords)[0] for h in [type(p)(r) for r in p.interiors]]
        d = dict(vertices=np.array(verts), segments=np.array(segs))
        if holes:
            d["holes"] = np.array(holes)
        T = tr.triangulate(d, "pqa2")
        V2, F = T["vertices"], T["triangles"]
        zt = top_z(V2[:, 0], V2[:, 1])
        for a, b, c in F:
            tris.append([(*V2[a], zt[a]), (*V2[b], zt[b]), (*V2[c], zt[c])])  # top (counter-clockwise -> up)
            tris.append([(*V2[a], 0), (*V2[c], 0), (*V2[b], 0)])  # bottom
        for ring in rings:
            c = np.array(ring.coords)
            orient = 1 if ring.is_ccw else -1
            if ring is not p.exterior:
                orient = -orient
            for i in range(len(c) - 1):
                p0, p1 = c[i], c[i + 1]
                if orient < 0:
                    p0, p1 = p1, p0
                z0, z1 = top_z(np.array([p0[0]]), np.array([p0[1]]))[0], top_z(np.array([p1[0]]), np.array([p1[1]]))[0]
                tris.append([(*p0, 0), (*p1, 0), (*p1, z1)])
                tris.append([(*p0, 0), (*p1, z1), (*p0, z0)])
    return np.array(tris)


def write_stl(path, tris):
    with open(path, "wb") as f:
        f.write(b"fabric print sample".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for t in tris:
            n = np.cross(t[1] - t[0], t[2] - t[0]); n = n / (np.linalg.norm(n) + 1e-20)
            f.write(struct.pack("<12fH", *n, *t.ravel(), 0))


def lines(points_list, width):
    return unary_union([LineString(p).buffer(width / 2, cap_style=2) for p in points_list])


os.makedirs("examples", exist_ok=True)
const = lambda h: (lambda x, y: np.full(len(x), h))

# 1. parallel stripes, 1 mm tall
g = lines([[(-40, y), (40, y)] for y in range(-25, 26, 10)], 3)
write_stl("examples/stripes_1mm.stl", extrude(g, const(1.0)))

# 2. spokes, 1.5 mm tall
g = lines([[(8 * math.cos(a), 8 * math.sin(a)), (40 * math.cos(a), 40 * math.sin(a))]
           for a in np.linspace(0, 2 * math.pi, 12, endpoint=False)], 3)
write_stl("examples/spokes_1.5mm.stl", extrude(g, const(1.5)))

# 3. spokes whose height ramps from 0.5 mm at the center to 3 mm at the tips
write_stl("examples/spokes_ramped.stl", extrude(g, lambda x, y: 0.5 + 2.5 * np.clip((np.hypot(x, y) - 8) / 32, 0, 1)))

# 4. concentric rings, 2 mm tall
rings = unary_union([Point(0, 0).buffer(r + 1.5, 24).difference(Point(0, 0).buffer(r - 1.5, 24)) for r in (12, 24, 36)])
write_stl("examples/rings_2mm.stl", extrude(rings, const(2.0)))
print("wrote", sorted(os.listdir("examples")))
