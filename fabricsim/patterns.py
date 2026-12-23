"""Print patterns, defined in PRINTED (stretched-fabric) coordinates, in mm.

A pattern is a list of (shapely geometry, material name, print height in mm),
plus the outline of the fabric piece.
"""
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union


def _square(size):
    return box(-size / 2, -size / 2, size / 2, size / 2)


def _disk(size):
    """Round fabric piece. Large unprinted corners are floppy and slow the solver down."""
    return Point(0, 0).buffer(size / 2 - 2, 32)


def stripes(size=100, width=3, spacing=10, height=1.0, material="vero", angle_deg=0):
    """Parallel lines running along x."""
    from shapely import affinity
    lines = []
    y = -size / 2 + spacing / 2
    while y < size / 2:
        lines.append(LineString([(-size, y), (size, y)]).buffer(width / 2, cap_style=2))
        y += spacing
    g = unary_union(lines)
    if angle_deg:
        g = affinity.rotate(g, angle_deg, origin=(0, 0))
    return dict(outline=_square(size), prints=[(g.intersection(_square(size)), material, height)])


def rings(size=100, width=3, spacing=10, height=1.0, material="vero"):
    """Concentric circles."""
    rs, r = [], spacing
    while r < size / 2:
        rs.append(Point(0, 0).buffer(r + width / 2, 16).difference(Point(0, 0).buffer(r - width / 2, 16)))
        r += spacing
    return dict(outline=_disk(size), prints=[(unary_union(rs), material, height)])


def grid(size=100, width=3, spacing=20, height=1.0, material="vero"):
    """Square grid of lines."""
    ls = []
    c = -size / 2 + spacing / 2
    while c < size / 2:
        ls.append(LineString([(-size, c), (size, c)]).buffer(width / 2, cap_style=2))
        ls.append(LineString([(c, -size), (c, size)]).buffer(width / 2, cap_style=2))
        c += spacing
    return dict(outline=_square(size), prints=[(unary_union(ls).intersection(_square(size)), material, height)])


def radial(size=100, width=3, n=12, inner=8, height=1.0, material="vero"):
    """Spokes from the center outward."""
    import math
    ls = []
    for k in range(n):
        a = 2 * math.pi * k / n
        ls.append(LineString([(inner * math.cos(a), inner * math.sin(a)),
                              (size * math.cos(a), size * math.sin(a))]).buffer(width / 2, cap_style=2))
    return dict(outline=_square(size), prints=[(unary_union(ls).intersection(_square(size)), material, height)])


PATTERNS = dict(stripes=stripes, rings=rings, grid=grid, radial=radial)
