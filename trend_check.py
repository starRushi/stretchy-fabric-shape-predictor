"""Sanity check: Vero stripe curl vs line height and vs pre-stretch (60 mm piece, coarse mesh).

Curl is measured by fitting a circle to the centerline of one stripe after release.
Expected: more pre-stretch -> tighter curl (smaller radius); taller lines -> gentler curl.
"""
import csv
import os

import numpy as np

from fabricsim import patterns, simulate


def stripe_radius(res, y0=5.0):
    m = np.abs(res["V0"][:, 1] - y0) < 0.6
    P = res["X"][m]
    P = P - P.mean(0)
    # best-fit plane of the stripe centerline, then a circle in that plane
    u, s, vt = np.linalg.svd(P)
    q = P @ vt[:2].T
    c = np.linalg.lstsq(np.column_stack([q, np.ones(len(q))]), (q ** 2).sum(1), rcond=None)[0]
    return np.sqrt(c[2] + (c[0] / 2) ** 2 + (c[1] / 2) ** 2)


rows = []
for stretch in (0.25, 0.5):
    for h in (0.2, 0.3, 0.5, 1.0):
        pat = patterns.stripes(size=60, spacing=10, material="vero", height=h)
        r = simulate.run(pat, prestretch=(stretch, stretch), mesh_size=3.0, workdir="runs/trend", verbose=False)
        rows.append(dict(prestretch=stretch, height_mm=h, curl_radius_mm=round(float(stripe_radius(r))),
                         converged=r["converged"]))
        print(rows[-1], flush=True)
os.makedirs("results", exist_ok=True)
with open("results/trend_vero_stripes.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
