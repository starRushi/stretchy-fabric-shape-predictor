"""Validation: a strip fully covered by Vero should curl like a Timoshenko bilayer.

Prints simulated radius of curvature next to the linear-elastic bilayer formula. They should be
within a few tens of percent (the formula assumes a linear fabric, the model uses neo-Hookean).
"""
import csv
import os

import numpy as np
from shapely.geometry import box

from fabricsim import params as P
from fabricsim import simulate

L, W = 60, 6
rows = []
for h in (0.2, 0.3, 0.5, 1.0):
    pat = dict(outline=box(-L / 2, -W / 2, L / 2, W / 2), prints=[(box(-L / 2, -W / 2, L / 2, W / 2), "vero", h)])
    r = simulate.run(pat, mesh_size=1.0, workdir="runs/bilayer", verbose=False)
    X = r["X"]
    m = np.abs(r["V0"][:, 1]) < 0.6
    x, z = X[m, 0], X[m, 2]
    c = np.linalg.lstsq(np.column_stack([x, z, np.ones_like(x)]), x ** 2 + z ** 2, rcond=None)[0]
    R = np.sqrt(c[2] + (c[0] / 2) ** 2 + (c[1] / 2) ** 2)
    t1, E1, E2 = P.FABRIC["thickness"], P.FABRIC["E"], P.MATERIALS["vero"]["E"]
    eps = 1 - 1 / (1 + P.PRESTRETCH[0])
    m_, n_ = t1 / h, E1 / E2
    kap = 6 * eps * (1 + m_) ** 2 / ((t1 + h) * (3 * (1 + m_) ** 2 + (1 + m_ * n_) * (m_ ** 2 + 1 / (m_ * n_))))
    rows.append(dict(vero_height_mm=h, simulated_radius_mm=round(R), timoshenko_radius_mm=round(1 / kap),
                     ratio=round(R * kap, 2)))
    print(rows[-1], flush=True)
os.makedirs("results", exist_ok=True)
with open("results/validation_bilayer.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
