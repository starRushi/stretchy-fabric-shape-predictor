"""Simulate The Jelly STL at a given printed diameter (mm), uniform scaling of the whole STL."""
import os
import pickle
import sys
import time

import numpy as np
from shapely import affinity
from shapely.geometry import box

from fabricsim import params as P
from fabricsim import render, simulate

D = float(sys.argv[1])
detail = sys.argv[2] if len(sys.argv) > 2 else "standard"   # "standard" or "accurate"
table = "table" in sys.argv[3:]                                # rest on a table with gravity
margin_frac = float(next((a.split("=")[1] for a in sys.argv[3:] if a.startswith("margin=")), 0.12))
frac = 60
m = pickle.load(open("/tmp/jelly_model.pkl", "rb"))
s = D / 6142.35                      # STL units -> mm
h_mesh = D / frac
fp_full = affinity.scale(m.footprint, s, s, origin=(0, 0))
h_line = simulate.line_mesh_for(dict(prints=[(fp_full, "agilus", 1)]), detail, h_mesh)
fp = fp_full.simplify((h_line or h_mesh) / 5)
x0, y0, x1, y1 = fp.bounds
mg = margin_frac * D
outline = box(x0 - mg, y0 - mg, x1 + mg, y1 + mg)
height = lambda xy: s * m.height(np.asarray(xy) / s)
pat = dict(outline=outline, prints=[(fp, "agilus", height)])
out = f"results_jelly/D{int(D)}mm" + ("" if detail == "standard" else f"_{detail}") + \
    (f"_table_m{int(100 * margin_frac)}" if table else "")
os.makedirs(out, exist_ok=True)
t = time.time()
res = simulate.run(pat, mesh_size=h_mesh, workdir=out, verbose=True, line_mesh_size=h_line, table=table)
summ = simulate.summary(res)
pickle.dump(res, open(os.path.join(out, "res.pkl"), "wb"))
note = (f"{detail} line detail, Agilus30, {D:.0f} mm across, lines {2*fp.area/fp.length:.2f} mm wide (avg), up to {m.max_height*s:.2f} mm tall, "
        f"50% x 50% stretch  |  released {summ['width_x']:.0f} x {summ['width_y']:.0f} mm, height {summ['height_z']:.1f} mm")
render.render(res, f"The Jelly at {D:.0f} mm", os.path.join(out, "view.png"), note)
if table:
    render.render_table(res, f"The Jelly at {D:.0f} mm, fabric margin {int(100 * margin_frac)}% of the print width",
                        os.path.join(out, "table.png"), note)
print("SUMMARY", D, summ, "converged", res["converged"], "time", round(time.time() - t), "s", flush=True)
