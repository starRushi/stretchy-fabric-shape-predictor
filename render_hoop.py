"""Views of a hoop result from the same angles as the photos: top, 3/4 and low side."""
import pickle
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from fabricsim.render import _shade

tags = sys.argv[1:]
fig = plt.figure(figsize=(16, 5.2 * len(tags)), dpi=100)
for row, tag in enumerate(tags):
    res = pickle.load(open(f"results_jelly/{tag}/res.pkl", "rb"))
    X, F, pm = res["X"], res["F"], res["face_mat"] >= 0
    r = res["hoop"]["diameter"] / 2
    edge_z = np.median(X[np.linalg.norm(X[:, :2], axis=1) > 0.995 * r, 2])
    X = X - [0, 0, edge_z]
    cols = np.where(pm[:, None], np.array([0.25, 0.68, 0.85]), np.array([0.95, 0.95, 0.93]))
    a = np.linspace(0, 2 * np.pi, 97)
    ring = [[(ro * np.cos(a[i]), ro * np.sin(a[i]), z0), (ro * np.cos(a[i + 1]), ro * np.sin(a[i + 1]), z0),
             (ro * np.cos(a[i + 1]), ro * np.sin(a[i + 1]), z1), (ro * np.cos(a[i]), ro * np.sin(a[i]), z1)]
            for i in range(96) for ro, z0, z1 in [(r + 3, -10, 0)]]
    peak = X[:, 2].max()
    for k, (el, az, lab) in enumerate([(90, -90, "from above"), (35, -90, "3/4 view"), (8, -90, "low side view")]):
        ax = fig.add_subplot(len(tags), 3, 3 * row + k + 1, projection="3d")
        ax.add_collection3d(Poly3DCollection(ring, facecolors=[(0.85, 0.75, 0.55)], edgecolors="none"))
        ax.add_collection3d(Poly3DCollection(X[F], facecolors=_shade(X, F, cols), edgecolors="none"))
        R = r + 8
        ax.set_xlim(-R, R); ax.set_ylim(-R, R); ax.set_zlim(-R + 30, R + 30); ax.set_box_aspect((1, 1, 1))
        ax.view_init(elev=el, azim=az)
        ax.set_axis_off()
        ax.set_title(f"{res.get('label', tag)}: {lab}" + (f"\npeak {peak:.0f} mm above the hoop edge, lowest {X[:,2].min():.0f} mm" if k == 2 else ""), fontsize=10)
fig.tight_layout()
fig.savefig(f"results_jelly/hoop_{'_'.join(tags)[:60]}.png")
print(f"results_jelly/hoop_{'_'.join(tags)[:60]}.png")
