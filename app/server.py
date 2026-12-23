"""Fabric Shape Predictor: local web app.

Run `python app/server.py` (or the packaged app). It starts a small web server on this computer only
(127.0.0.1) and opens the page in the default browser. Nothing is sent anywhere else.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    ROOT = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)), "app")
else:
    sys.path.insert(0, os.path.join(ROOT, ".."))

from fabricsim import params as P  # noqa: E402
from fabricsim import simulate  # noqa: E402
from fabricsim import stl_import as S  # noqa: E402

STATIC = os.path.join(ROOT, "static")
WORK = tempfile.mkdtemp(prefix="fabricsim_")
QUALITY = {"preview": 1500, "standard": 4000, "fine": 10000}  # target triangle counts
MATERIALS = {
    "agilus": dict(label="Agilus30 (flexible)", law="neohookean", E=1.1, nu=0.45),
    "vero": dict(label="Vero (rigid)", law="stvk", E=2000.0, nu=0.35),
}

models = {}  # id -> PrintModel
jobs = {}    # id -> dict
lock = threading.Lock()


def footprint_json(geom):
    polys = list(getattr(geom, "geoms", [geom]))
    out = []
    for p in polys:
        if p.is_empty or p.geom_type != "Polygon":
            continue
        out.append([np.round(np.array(p.exterior.coords), 3).tolist()] +
                   [np.round(np.array(r.coords), 3).tolist() for r in p.interiors])
    return out


def _hoop(settings):
    if settings.get("fabric_mode") == "hoop":
        return dict(diameter=float(settings.get("hoop_d", 254)), tension=float(settings.get("hoop_tension", 0)) / 100)
    return None


def _stretch(settings):
    return (float(settings.get("stretch_x", 50)) / 100, float(settings.get("stretch_y", 50)) / 100)


def preview(model, settings):
    outline = model.fabric_outline(float(settings.get("margin", 10)), _size(settings))
    if _hoop(settings):  # the piece of fabric that ends up inside the hoop, in as-printed coordinates
        from shapely import affinity
        hp = simulate.hoop_pattern(model.pattern("x", 0), _hoop(settings), _stretch(settings))
        fb = model.footprint.bounds
        outline = affinity.translate(hp["outline"], (fb[0] + fb[2]) / 2, (fb[1] + fb[3]) / 2)
    x0, y0, x1, y1 = outline.bounds
    n = 160
    xs, ys = np.linspace(x0, x1, n), np.linspace(y0, y1, n)
    gx, gy = np.meshgrid(xs, ys)
    h = model.height(np.column_stack([gx.ravel(), gy.ravel()])).reshape(n, n)
    return dict(outline=footprint_json(outline), footprint=footprint_json(model.footprint), bounds=[x0, y0, x1, y1],
                grid=dict(n=n, h=np.round(h, 3).tolist()), info=model.info())


def _size(settings):
    if settings.get("fabric_mode") == "size":
        return (float(settings["fabric_w"]), float(settings["fabric_h"]))
    return None


def run_job(job_id, model, settings):
    job = jobs[job_id]

    def progress(f, msg):
        job["progress"], job["message"] = f, msg

    try:
        mat = settings.get("material", "agilus")
        if mat == "custom":
            materials = {"custom": dict(law="neohookean", E=float(settings["custom_E"]), nu=0.45)}
        else:
            m = MATERIALS[mat]
            materials = {mat: dict(law=m["law"], E=m["E"], nu=m["nu"])}
        mat_name = list(materials)[0]
        pattern = model.pattern(mat_name, float(settings.get("margin", 10)), _size(settings))
        hoop = _hoop(settings)
        stretch = _stretch(settings)
        size_outline = simulate.hoop_pattern(pattern, hoop, stretch)["outline"] if hoop else pattern["outline"]
        mesh_size = S.mesh_size_for(size_outline, QUALITY[settings.get("quality", "standard")])
        detail = settings.get("line_detail", "standard")
        line_mesh = simulate.line_mesh_for(pattern, detail, mesh_size)
        fabric = dict(E=float(settings.get("fabric_E", P.FABRIC["E"])), nu=P.FABRIC["nu"],
                      thickness=float(settings.get("fabric_t", P.FABRIC["thickness"])),
                      bending=float(settings.get("fabric_B", P.FABRIC["bending"])))
        P.FABRIC_AREAL_DENSITY = float(settings.get("fabric_gsm", 200))
        P.RESIN_DENSITY = float(settings.get("resin_density", 1.15))
        table = bool(settings.get("table", False))
        res = simulate.run(pattern, prestretch=stretch, fabric=fabric, materials=materials, mesh_size=mesh_size,
                           workdir=os.path.join(WORK, job_id), verbose=False, contact=bool(settings.get("contact", True)),
                           on_progress=progress, cancel=job["cancel"], line_mesh_size=line_mesh, table=table, hoop=hoop)
        res["fabric_t"] = fabric["thickness"]
        job["result"] = res
        summ = simulate.summary(res)
        job["summary"] = dict(
            released_x=round(summ["width_x"], 1), released_y=round(summ["width_y"], 1), height=round(summ["height_z"], 1),
            printed_x=round(float(np.ptp(res["V0"][:, 0])), 1), printed_y=round(float(np.ptp(res["V0"][:, 1])), 1),
            converged=bool(res["converged"]), seconds=round(res["seconds"], 1), triangles=int(len(res["F"])),
            mesh_size=round(mesh_size, 2), leftover_force_mN=None if res["leftover_force"] is None else round(1000 * res["leftover_force"], 2),
            closest=res["closest"], material=mat_name, stretch=[stretch[0] * 100, stretch[1] * 100],
            line_detail=detail, resin_match=round(simulate.resin_check(res, pattern), 3), on_table=table,
            hoop_d=hoop["diameter"] if hoop else None, hoop_depth=P.HOOP_DEPTH,
            hoop_z0=(0.0 if table else -P.HOOP_DEPTH) if hoop else None,
            weight_g=round(_weight_g(res.get("log", "")), 2) if table else None)
        job["state"], job["progress"], job["message"] = "done", 1.0, "Done"
    except simulate.Cancelled:
        job["state"], job["message"] = "cancelled", "Cancelled"
    except Exception as e:  # report the problem in the page
        traceback.print_exc()
        job["state"], job["message"] = "error", str(e)


def _vertex_normals(X, F):
    n = np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]])
    vn = np.zeros_like(X)
    for k in range(3):
        np.add.at(vn, F[:, k], n)
    return vn / (np.linalg.norm(vn, axis=1, keepdims=True) + 1e-12)


def print_solid(Xall, res, fabric_t=None):
    """Resin as a solid sitting on the fabric's top surface, as thick as the print, with side walls.

    The base sits on the fabric surface (fabric mid-surface + half the fabric thickness along the fabric
    normal, on the print side) and the top is one print height above it, so the resin can never end up
    hidden inside the fabric when both are drawn."""
    nV = len(res["V0"])
    F, PF, fm, fh = res["F"], res["PF"], res["face_mat"], res["face_h"]
    if len(PF) == 0:
        return [], []
    t = res.get("fabric_t", P.FABRIC["thickness"]) if fabric_t is None else fabric_t
    vn = _vertex_normals(Xall[:nV], F)
    below = {}
    for f_fab, f_top in zip(F[fm >= 0], PF):
        for a, b in zip(f_fab, f_top):
            below[int(b)] = int(a)
    hsum, cnt = {}, {}
    for f_top, h in zip(PF, fh[fm >= 0]):
        for b in f_top:
            hsum[int(b)] = hsum.get(int(b), 0) + h; cnt[int(b)] = cnt.get(int(b), 0) + 1
    tops = sorted(below)
    idx = {v: k for k, v in enumerate(tops)}
    n = len(tops)
    pos = np.zeros((2 * n, 3))
    for v, k in idx.items():
        fv = below[v]
        nrm = vn[fv] if np.dot(vn[fv], Xall[v] - Xall[fv]) >= 0 else -vn[fv]  # point to the print side
        base = Xall[fv] + nrm * (t / 2 - 0.02 * t)   # slightly inside the fabric surface so they touch
        pos[n + k] = base
        pos[k] = base + nrm * (hsum[v] / cnt[v] + 0.02 * t)
    faces = [[idx[a], idx[b], idx[c]] for a, b, c in PF]
    faces += [[n + idx[a], n + idx[c], n + idx[b]] for a, b, c in PF]
    count = {}
    for a, b, c in PF:
        for e in ((a, b), (b, c), (c, a)):
            k = tuple(sorted(e)); count[k] = count.get(k, 0) + 1
    for a, b, c in PF:
        for p_, q_ in ((a, b), (b, c), (c, a)):
            if count[tuple(sorted((p_, q_)))] == 1:
                i, j = idx[p_], idx[q_]
                faces += [[i, n + i, n + j], [i, n + j, j]]
    return pos, faces


def _weight_g(log):
    import re
    m = re.search(r"part weighs ([0-9.eE+-]+) g", log)
    return float(m.group(1)) if m else 0.0


def mesh_json(res):
    c = res["X"].mean(0)
    if res.get("on_table"):
        c[2] = 0.0  # table stays at z = 0
    if res.get("hoop"):
        c[:] = 0.0  # hoop stays centered, fabric edge at its own height
    X = res["Xall"] - c
    X0 = res["Xall0"] - res["V0"].mean(0)
    nV = len(res["V0"])
    solid, sf = print_solid(X, res, fabric_t=0.0)   # viewer draws the fabric as a thin sheet
    solid0, _ = print_solid(X0, res, fabric_t=0.0)
    r4 = lambda a: np.round(np.asarray(a), 4).ravel().tolist()
    out = dict(fabric_vertices=r4(X[:nV]), fabric_flat=r4(X0[:nV]), fabric_faces=res["F"].ravel().tolist(),
               print_vertices=r4(solid), print_flat=r4(solid0), print_faces=np.asarray(sf, int).ravel().tolist())
    if res.get("on_table") and res.get("Xall_free") is not None:
        Xf = res["Xall_free"] - res["Xall_free"][:nV].mean(0)
        solidf, _ = print_solid(Xf, res, fabric_t=0.0)
        out.update(fabric_free=r4(Xf[:nV]), print_free=r4(solidf))
    return out


def _slab(X, F, t):
    """Thicken a surface by t (t/2 each side), closing the open boundary with side walls."""
    n_ = np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]])
    vn = np.zeros_like(X)
    for k in range(3):
        np.add.at(vn, F[:, k], n_)
    vn /= np.linalg.norm(vn, axis=1, keepdims=True) + 1e-12
    n = len(X)
    P_ = np.vstack([X + vn * t / 2, X - vn * t / 2])
    faces = [list(f) for f in F] + [[n + f[0], n + f[2], n + f[1]] for f in F]
    count = {}
    for a, b, c in F:
        for e in ((a, b), (b, c), (c, a)):
            k = tuple(sorted(e)); count[k] = count.get(k, 0) + 1
    for a, b, c in F:
        for p_, q_ in ((a, b), (b, c), (c, a)):
            if count[tuple(sorted((p_, q_)))] == 1:
                faces += [[q_, p_, n + p_], [q_, n + p_, n + q_]]
    return P_, np.array(faces)


def solids(res):
    """Released shape as closed solids: fabric at its thickness, and the resin on top.
    Closed solids show from every side in any 3D viewer."""
    X = res["Xall"] - res["X"].mean(0)
    nV = len(res["V0"])
    fx, ff = _slab(X[:nV], res["F"], res.get("fabric_t", P.FABRIC["thickness"]))
    px, pf = print_solid(X, res)
    return (fx, ff), (np.asarray(px).reshape(-1, 3), np.asarray(pf, int).reshape(-1, 3))


def stl_bytes(res):
    import struct
    (fx, ff), (px, pf) = solids(res)
    tris = np.concatenate([fx[ff], px[pf]]) if len(pf) else fx[ff]
    buf = io.BytesIO()
    buf.write(b"Fabric Shape Predictor result".ljust(80, b" "))
    buf.write(struct.pack("<I", len(tris)))
    for t in tris:
        n = np.cross(t[1] - t[0], t[2] - t[0]); n = n / (np.linalg.norm(n) + 1e-20)
        buf.write(struct.pack("<12fH", *n, *t.ravel(), 0))
    return buf.getvalue()


def obj_text(res):
    (fx, ff), (px, pf) = solids(res)
    lines = ["# Fabric Shape Predictor result (mm). 'fabric' = fabric at its thickness, 'resin' = printed resin"]
    lines += [f"v {x:.5f} {y:.5f} {z:.5f}" for x, y, z in np.vstack([fx, px])]
    lines.append("g fabric")
    lines += [f"f {a+1} {b+1} {c+1}" for a, b, c in ff]
    if len(pf):
        o = len(fx) + 1
        lines.append("g resin")
        lines += [f"f {a+o} {b+o} {c+o}" for a, b, c in pf]
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urlparse(self.path)
        parts = [p for p in u.path.split("/") if p]
        if not parts:
            return self._static("index.html")
        if parts[0] == "static":
            return self._static("/".join(parts[1:]))
        if parts[:2] == ["api", "job"] and len(parts) >= 3:
            job = jobs.get(parts[2])
            if not job:
                return self._send(404, {"error": "unknown job"})
            if len(parts) == 3:
                return self._send(200, {k: job[k] for k in ("state", "progress", "message", "summary")})
            if parts[3] == "mesh" and job.get("result"):
                return self._send(200, mesh_json(job["result"]))
            if parts[3] == "result.stl" and job.get("result"):
                return self._send(200, stl_bytes(job["result"]), "model/stl",
                                  {"Content-Disposition": f'attachment; filename="{job["name"]}_released.stl"'})
            if parts[3] == "result.obj" and job.get("result"):
                return self._send(200, obj_text(job["result"]), "text/plain",
                                  {"Content-Disposition": f'attachment; filename="{job["name"]}_released.obj"'})
        if parts == ["api", "defaults"]:
            return self._send(200, dict(fabric_E=P.FABRIC["E"], fabric_t=P.FABRIC["thickness"], fabric_B=P.FABRIC["bending"],
                                        materials={k: v["label"] for k, v in MATERIALS.items()}))
        self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        parts = [p for p in u.path.split("/") if p]
        try:
            if parts == ["api", "import"]:
                q = parse_qs(u.query)
                n = int(self.headers.get("Content-Length", 0))
                data = self.rfile.read(n)
                tris = S.orient(S.read_stl(data), q.get("up", ["z"])[0], q.get("units", ["mm"])[0])
                model = S.PrintModel(tris)
                mid = uuid.uuid4().hex[:10]
                models[mid] = model
                settings = json.loads(q.get("settings", ["{}"])[0])
                return self._send(200, dict(model=mid, **preview(model, settings)))
            if parts == ["api", "preview"]:
                body = self._json_body()
                return self._send(200, preview(models[body["model"]], body.get("settings", {})))
            if parts == ["api", "run"]:
                body = self._json_body()
                model = models[body["model"]]
                jid = uuid.uuid4().hex[:10]
                name = os.path.splitext(os.path.basename(body.get("name", "print")))[0] or "print"
                jobs[jid] = dict(state="running", progress=0.0, message="Starting", summary=None, result=None,
                                 cancel=threading.Event(), name=name)
                threading.Thread(target=run_job, args=(jid, model, body.get("settings", {})), daemon=True).start()
                return self._send(200, dict(job=jid))
            if parts[:2] == ["api", "job"] and len(parts) == 4 and parts[3] == "cancel":
                job = jobs.get(parts[2])
                if job:
                    job["cancel"].set()
                return self._send(200, {"ok": True})
        except S.STLError as e:
            return self._send(400, {"error": str(e)})
        except KeyError:
            return self._send(400, {"error": "Please import the STL again (the app was restarted)."})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e)})
        self._send(404, {"error": "not found"})

    def _static(self, rel):
        path = os.path.normpath(os.path.join(STATIC, rel))
        if not path.startswith(STATIC) or not os.path.isfile(path):
            return self._send(404, {"error": "not found"})
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
                 ".svg": "image/svg+xml", ".txt": "text/plain"}.get(os.path.splitext(path)[1], "application/octet-stream")
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype)


def unquarantine():
    """macOS marks downloaded files as quarantined, which can block the bundled solver from starting even after
    the app itself was approved. The app may clear that flag on its own files."""
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        import subprocess
        try:
            subprocess.run(["xattr", "-dr", "com.apple.quarantine", os.path.dirname(sys.executable)],
                           capture_output=True, timeout=30)
        except Exception:
            pass


def main():
    unquarantine()
    port = int(os.environ.get("FABRICSIM_PORT", "0"))
    for p in ([port] if port else [8765, 8766, 8767, 0]):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Fabric Shape Predictor is running at {url}")
    print("Keep this window open while you use the app. Close it to quit.")
    if not os.environ.get("FABRICSIM_NO_BROWSER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
