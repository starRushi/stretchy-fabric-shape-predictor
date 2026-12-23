"""Turn a pattern into a triangle mesh whose edges follow the print outlines."""
import numpy as np
import shapely
import triangle as tr
from shapely.geometry import LineString, MultiLineString
from shapely.ops import unary_union


def _lines(geom):
    """All boundary lines of a (multi)polygon as a list of LineStrings."""
    b = geom.boundary
    if b.is_empty:
        return []
    if isinstance(b, LineString):
        return [b]
    return list(getattr(b, "geoms", [b]))


def line_width(geom):
    """Average width of the printed lines (area x 2 / perimeter)."""
    return 2 * geom.area / max(geom.length, 1e-12)


def build_mesh(pattern, materials, h=1.5, h_line=None):
    """Triangle mesh of the fabric piece, with edges following the print outlines.

    h: triangle size in the open fabric. h_line: triangle size along and inside the printed lines
    (line-accurate mode). Triangles grade smoothly from h_line near the lines to h away from them."""
    outline = pattern["outline"]
    prints = [(g.intersection(outline), m, z) for g, m, z in pattern["prints"]]
    h_line = h if not h_line else min(h_line, h)

    # Densify outlines to their mesh size, then node them so crossings become shared vertices.
    all_lines = [shapely.segmentize(l, h) for l in _lines(outline)]
    for g, _, _ in prints:
        all_lines += [shapely.segmentize(l, h_line) for l in _lines(g)]
    noded = unary_union(all_lines)
    # snap to a fine grid so nearly-coincident points (e.g. where a hoop edge cuts the print) merge;
    # otherwise the mesher can refine forever around them
    noded = shapely.set_precision(noded, min(h, h_line) / 40)
    segs_geoms = list(getattr(noded, "geoms", [noded]))

    key = {}
    verts, segs = [], []

    def vid(p):
        k = (round(p[0], 6), round(p[1], 6))
        if k not in key:
            key[k] = len(verts)
            verts.append(k)
        return key[k]

    for ls in segs_geoms:
        c = list(ls.coords)
        for a, b in zip(c[:-1], c[1:]):
            ia, ib = vid(a), vid(b)
            if ia != ib:
                segs.append((ia, ib))

    area = np.sqrt(3) / 4 * h * h
    T = tr.triangulate(dict(vertices=np.array(verts), segments=np.array(segs)), f"pq30a{area:.6f}")
    V2, F = T["vertices"], T["triangles"]

    # Label each triangle by the print region containing its centroid (later entries win).
    cen = V2[F].mean(axis=1)
    mat_names = list(materials.keys())
    face_mat = -np.ones(len(F), dtype=int)
    face_h = np.zeros(len(F))
    for g, m, z in prints:
        inside = shapely.contains_xy(g, cen[:, 0], cen[:, 1])
        if callable(z):  # height read from a model (e.g. an STL top surface)
            hz = z(cen[inside])
            idx = np.where(inside)[0]
            keep = hz > 0
            face_mat[idx[keep]] = mat_names.index(m)
            face_h[idx[keep]] = hz[keep]
        else:
            face_mat[inside] = mat_names.index(m)
            face_h[inside] = z
    V = np.column_stack([V2, np.zeros(len(V2))])
    return V, F, face_mat, face_h
