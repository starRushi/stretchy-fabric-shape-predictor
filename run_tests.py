"""Run the standard test patterns and save pictures + a summary table.

usage: python3 run_tests.py [--mesh 2.0] [--size 100]
"""
import argparse
import csv
import os

from fabricsim import params as P
from fabricsim import patterns, render, simulate

ap = argparse.ArgumentParser()
ap.add_argument("--mesh", type=float, default=2.0, help="triangle size in mm")
ap.add_argument("--size", type=float, default=100, help="fabric piece size in mm")
ap.add_argument("--out", default="results")
ap.add_argument("--only", default="", help="run only cases whose name contains this text")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)

CASES = [
    ("stripes", "vero", 0.3), ("stripes", "agilus", 3.0),
    ("rings", "vero", 0.3), ("rings", "agilus", 3.0),
    ("grid", "vero", 0.3), ("grid", "agilus", 3.0),
    ("radial", "vero", 0.3), ("radial", "agilus", 3.0),
]

summary_path = os.path.join(args.out, "summary.csv")
rows = list(csv.DictReader(open(summary_path))) if os.path.exists(summary_path) else []
for name, mat, h in CASES:
    tag = f"{name}_{mat}_{h}mm"
    if args.only not in tag:
        continue
    rows = [r for r in rows if r["case"] != tag]
    pat = patterns.PATTERNS[name](size=args.size, material=mat, height=h)
    res = simulate.run(pat, mesh_size=args.mesh, workdir=os.path.join(args.out, tag), verbose=False)
    s = simulate.summary(res)
    note = (f"{mat} {h} mm lines on fabric stretched {int(100*P.PRESTRETCH[0])}% x {int(100*P.PRESTRETCH[1])}%  |  "
            f"released size {s['width_x']:.0f} x {s['width_y']:.0f} mm, height {s['height_z']:.1f} mm")
    render.render(res, tag.replace("_", "  "), os.path.join(args.out, tag + ".png"), note)
    rows.append(dict(case=tag, faces=len(res["F"]), converged=res["converged"], seconds=round(res["seconds"], 1),
                     **{k: round(float(v), 2) for k, v in s.items()}))
    print(rows[-1], flush=True)

    with open(summary_path, "w", newline="") as f:  # save after every case
        w = csv.DictWriter(f, fieldnames=list(rows[-1].keys()))
        w.writeheader(); w.writerows(rows)
