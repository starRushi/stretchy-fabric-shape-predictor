"""The Jelly printed at a given diameter, released and mounted in an embroidery hoop.

usage: python3 run_hoop.py <print diameter mm> <hoop diameter mm> [standard|accurate] [frac=60] [E=1.1]
                           [table] [tension=0.0] [stretch=0.5] [tag=name]
"""
import os
import pickle
import sys
import time

import numpy as np
from shapely import affinity

from fabricsim import params as P
from fabricsim import render, simulate

D, hoop_d = float(sys.argv[1]), float(sys.argv[2])
opts = sys.argv[3:]
get = lambda k, d: next((a.split("=")[1] for a in opts if a.startswith(k + "=")), d)
detail = "accurate" if "accurate" in opts else "standard"
frac, E, tension, stretch = float(get("frac", 60)), float(get("E", 1.1)), float(get("tension", 0.0)), float(get("stretch", 0.5))
table = "table" in opts
push = float(get("push", 0))
tag = get("tag", f"hoop_D{int(D)}_{detail}_f{int(frac)}_E{E}_s{stretch}" + ("_table" if table else ""))

m = pickle.load(open("/tmp/jelly_model.pkl", "rb"))
s = D / 6142.35
h_mesh = D / frac
fp_full = affinity.scale(m.footprint, s, s, origin=(0, 0))
h_line = simulate.line_mesh_for(dict(prints=[(fp_full, "agilus", 1)]), detail, h_mesh)
fp = fp_full.simplify((h_line or h_mesh) / 5)
height = lambda xy: s * m.height(np.asarray(xy) / s)
pat = dict(outline=fp.envelope, prints=[(fp, "resin", height)])
out = f"results_jelly/{tag}"
os.makedirs(out, exist_ok=True)
t = time.time()
res = simulate.run(pat, prestretch=(stretch, stretch), materials={"resin": dict(law="neohookean", E=E, nu=0.45)},
                   mesh_size=h_mesh, workdir=out, verbose=True, line_mesh_size=h_line, table=table,
                   hoop=dict(diameter=hoop_d, tension=tension, push=push))
res["fabric_t"] = P.FABRIC["thickness"]
pickle.dump(res, open(os.path.join(out, "res.pkl"), "wb"))
X = res["X"]
print("SUMMARY", tag, "peak height", round(float(X[:, 2].max()), 1), "lowest", round(float(X[:, 2].min()), 1),
      "converged", res["converged"], "time", round(time.time() - t), "s", flush=True)
