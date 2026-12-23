"""Render a simulation result: top view of the printed pattern and two 3D views of the released shape."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LightSource
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

FABRIC_RGB = np.array([0.80, 0.82, 0.84])
MAT_RGB = {"vero": np.array([0.12, 0.43, 0.55]), "agilus": np.array([0.85, 0.45, 0.20])}


def face_colors(res):
    cols = np.tile(FABRIC_RGB, (len(res["F"]), 1))
    for k, name in enumerate(res["materials"]):
        cols[res["face_mat"] == k] = MAT_RGB.get(name, np.array([0.5, 0.2, 0.6]))
    return cols


def _shade(X, F, cols):
    n = np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    light = np.array([-0.4, -0.5, 0.77]); light /= np.linalg.norm(light)
    s = 0.45 + 0.55 * np.abs(n @ light)
    return np.clip(cols * s[:, None], 0, 1)


def _equal(ax, X):
    c = (X.max(0) + X.min(0)) / 2
    r = (X.max(0) - X.min(0)).max() / 2
    ax.set_xlim(c[0] - r, c[0] + r); ax.set_ylim(c[1] - r, c[1] + r); ax.set_zlim(c[2] - r, c[2] + r)
    ax.set_box_aspect((1, 1, 1))


def render(res, title, path, note=""):
    V0, X, F = res["V0"], res["X"] - res["X"].mean(0), res["F"]
    cols = face_colors(res)
    fig = plt.figure(figsize=(13, 4.6), dpi=110)
    ax0 = fig.add_subplot(1, 3, 1)
    ax0.tripcolor(V0[:, 0], V0[:, 1], F, facecolors=np.zeros(len(F)), cmap="Greys", edgecolors="none", alpha=0)
    from matplotlib.collections import PolyCollection
    ax0.add_collection(PolyCollection(V0[F][:, :, :2], facecolors=cols, edgecolors="none"))
    ax0.set_aspect("equal"); ax0.set_xlim(V0[:, 0].min(), V0[:, 0].max()); ax0.set_ylim(V0[:, 1].min(), V0[:, 1].max())
    ax0.set_title("As printed (fabric stretched)", fontsize=10)
    ax0.set_xlabel("mm")
    for i, (el, az, lab) in enumerate([(28, -55, "Released: 3/4 view"), (2, -90, "Released: side view (along y)")]):
        ax = fig.add_subplot(1, 3, i + 2, projection="3d")
        pc = Poly3DCollection(X[F], facecolors=_shade(X, F, cols), edgecolors="none")
        ax.add_collection3d(pc)
        _equal(ax, X)
        ax.view_init(elev=el, azim=az)
        ax.set_title(lab, fontsize=10)
        ax.tick_params(labelsize=7)
    fig.suptitle(title + ("\n" + note if note else ""), fontsize=11)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def render_table(res, title, path, note=""):
    if res.get("Xall_free") is None:
        return render_on_table(res, title, path, note)
    return _render_table_vs_free(res, title, path, note)


def render_on_table(res, title, path, note=""):
    """3/4 and side views of a part released on the table."""
    F, X = res["F"], res["X"]
    cols = face_colors(res)
    fig = plt.figure(figsize=(13, 4.8), dpi=100)
    for k, (el, az, view) in enumerate([(28, -55, "3/4 view"), (0, -90, "side view")]):
        ax = fig.add_subplot(1, 2, k + 1, projection="3d")
        ax.add_collection3d(Poly3DCollection(X[F], facecolors=_shade(X, F, cols), edgecolors="none"))
        x0, y0, x1, y1 = X[:, 0].min() - 5, X[:, 1].min() - 5, X[:, 0].max() + 5, X[:, 1].max() + 5
        ax.add_collection3d(Poly3DCollection([[(x0, y0, -0.3), (x1, y0, -0.3), (x1, y1, -0.3), (x0, y1, -0.3)]],
                                             facecolors=[(0.55, 0.42, 0.30, 0.35)], edgecolors="none"))
        _equal(ax, np.vstack([X, [[X[:, 0].mean(), X[:, 1].mean(), 0]]]))
        ax.view_init(elev=el, azim=az)
        ax.set_title(f"Released on the table, with gravity: {view}", fontsize=10)
        ax.tick_params(labelsize=7)
    fig.suptitle(title + ("\n" + note if note else ""), fontsize=11)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _render_table_vs_free(res, title, path, note=""):
    """Free-floating shape vs. the same part resting on a table under gravity (3/4 and side views)."""
    from matplotlib.patches import Rectangle  # noqa: F401
    nV = len(res["V0"])
    F = res["F"]
    cols = face_colors(res)
    Xt = res["X"]
    Xf = res["Xall_free"][:nV]
    Xf = Xf - Xf.mean(0)
    fig = plt.figure(figsize=(13, 8.6), dpi=100)
    for row, (X, lab) in enumerate([(Xf, "Free (no gravity)"), (Xt, "Resting on a table, with gravity")]):
        for k, (el, az, view) in enumerate([(28, -55, "3/4 view"), (0, -90, "side view")]):
            ax = fig.add_subplot(2, 2, 2 * row + k + 1, projection="3d")
            ax.add_collection3d(Poly3DCollection(X[F], facecolors=_shade(X, F, cols), edgecolors="none"))
            if row == 1:
                x0, y0 = X[:, 0].min() - 5, X[:, 1].min() - 5
                x1, y1 = X[:, 0].max() + 5, X[:, 1].max() + 5
                tbl = [[(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)]]
                ax.add_collection3d(Poly3DCollection(tbl, facecolors=[(0.55, 0.42, 0.30, 0.35)], edgecolors="none"))
            _equal(ax, np.vstack([X, [[X[:, 0].mean(), X[:, 1].mean(), 0]]]) if row == 1 else X)
            ax.view_init(elev=el, azim=az)
            ax.set_title(f"{lab}: {view}", fontsize=10)
            ax.tick_params(labelsize=7)
    fig.suptitle(title + ("\n" + note if note else ""), fontsize=11)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
