"""Export a released result as closed solids (fabric slab + resin slab) so it shows from every side."""
import pickle
import sys

import numpy as np

sys.path.insert(0, "app")
from server import print_solid  # noqa: E402


def vertex_normals(X, F):
    n = np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]])
    vn = np.zeros_like(X)
    for k in range(3):
        np.add.at(vn, F[:, k], n)
    return vn / (np.linalg.norm(vn, axis=1, keepdims=True) + 1e-12)


def slab(X, F, t):
    """Thicken a surface by t (t/2 each side), with walls along the open boundary."""
    vn = vertex_normals(X, F)
    n = len(X)
    P = np.vstack([X + vn * t / 2, X - vn * t / 2])
    faces = [list(f) for f in F] + [[n + f[0], n + f[2], n + f[1]] for f in F]
    count = {}
    for a, b, c in F:
        for e in ((a, b), (b, c), (c, a)):
            k = tuple(sorted(e)); count[k] = count.get(k, 0) + 1
    for a, b, c in F:
        for p, q in ((a, b), (b, c), (c, a)):
            if count[tuple(sorted((p, q)))] == 1:
                faces += [[q, p, n + p], [q, n + p, n + q]]
    return P, np.array(faces)


def export(res, path, fabric_t=0.5):
    c = res["X"].mean(0)
    Xall = res["Xall"] - c
    nV = len(res["V0"])
    fx, ff = slab(Xall[:nV], res["F"], fabric_t)
    px, pf = print_solid(Xall, res)
    px, pf = np.asarray(px), np.asarray(pf, int)
    with open(path, "w") as out:
        out.write("# released shape, mm. 'fabric' = fabric at its thickness, 'resin' = printed resin\n")
        for v in np.vstack([fx, px]):
            out.write(f"v {v[0]:.4f} {v[1]:.4f} {v[2]:.4f}\n")
        out.write("g fabric\n")
        out.writelines(f"f {a+1} {b+1} {c+1}\n" for a, b, c in ff)
        out.write("g resin\n")
        o = len(fx) + 1
        out.writelines(f"f {a+o} {b+o} {c+o}\n" for a, b, c in pf)


if __name__ == "__main__":
    for D in (50, 100, 150):
        res = pickle.load(open(f"results_jelly/D{D}mm/res.pkl", "rb"))
        export(res, f"/mnt/user-data/outputs/jelly/The_Jelly_{D//10}cm_released.obj")
        print("wrote", D)
