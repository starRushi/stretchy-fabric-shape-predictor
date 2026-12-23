"""Top-down + 3/4 + side views of The Jelly results, matching the photo's top-down angle."""
import pickle
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from fabricsim.render import _equal, _shade, face_colors

runs = sys.argv[1:]   # folder names under results_jelly, e.g. D50mm D50mm_accurate
sizes = runs
fig = plt.figure(figsize=(15, 4.6 * len(sizes)), dpi=100)
for row, D in enumerate(sizes):
    res = pickle.load(open(f"results_jelly/{D}/res.pkl", "rb"))
    label = ("Line-accurate" if "accurate" in D else "Standard") + f", {int(D[1:].split('mm')[0]) / 10:.0f} cm"
    X, F = res["X"] - res["X"].mean(0), res["F"]
    # orient so the print side faces the camera: flip if the printed faces' mean normal points down
    n = np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]])
    pm = res["face_mat"] >= 0
    if n[pm, 2].sum() < 0:
        X = X * np.array([1, -1, -1])
    cols = face_colors(res)
    cols[~pm] = np.array([0.93, 0.93, 0.92])
    for k, (el, az, lab) in enumerate([(90, -90, "Released, from above (like the photo)"),
                                         (30, -60, "Released, 3/4 view"), (0, -90, "Released, side view")]):
        ax = fig.add_subplot(len(sizes), 3, 3 * row + k + 1, projection="3d")
        ax.add_collection3d(Poly3DCollection(X[F], facecolors=_shade(X, F, cols), edgecolors="none"))
        _equal(ax, X)
        ax.view_init(elev=el, azim=az)
        ax.set_title(f"{label}. {lab}", fontsize=10)
        ax.tick_params(labelsize=6)
        if el == 90:
            ax.set_zticks([])
fig.suptitle("The Jelly: predicted shape after release (Agilus30 on spandex, 50% x 50% stretch, placeholder materials)", fontsize=12)
fig.tight_layout()
fig.savefig("results_jelly/jelly_compare.png" if any("accurate" in r for r in runs) else "results_jelly/jelly_views.png")
