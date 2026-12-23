"""Write a scene file, run the C++ solver, and read the result back."""
import os
import re
import subprocess
import sys
import tempfile
import time

import numpy as np

from . import params as P
from .mesh import build_mesh, line_width

HERE = os.path.dirname(os.path.abspath(__file__))


def solver_path():
    """Find the compiled solver: env override, bundled app, or the development build."""
    exe = "release_sim.exe" if os.name == "nt" else "release_sim"
    cands = [os.environ.get("FABRICSIM_SOLVER", "")]
    if getattr(sys, "frozen", False):
        cands.append(os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)), "solver", exe))
    cands += [os.path.join(HERE, "..", "solver", "build", exe), os.path.join(HERE, "..", "solver", "build", "Release", exe)]
    for c in cands:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    raise FileNotFoundError("Solver not found. Build it first (see README).")


class Cancelled(Exception):
    pass


def initial_z(V, amplitude):
    """Tiny dome toward the print side (+z) plus noise, so the solver can pick a buckled branch."""
    if amplitude == 0:
        return np.zeros(len(V))
    R = np.max(np.linalg.norm(V[:, :2], axis=1))
    r2 = (V[:, 0] ** 2 + V[:, 1] ** 2) / R ** 2
    rng = np.random.default_rng(0)
    return amplitude * (1 - r2) + 0.01 * amplitude * rng.standard_normal(len(V))


def two_layer(V, F, face_mat, face_h, fabric, materials):
    """Add a top layer of vertices for the print, tied to the fabric layer by stiff springs.

    The print's mid-plane sits (print height + fabric thickness)/2 above the fabric mid-plane,
    so fabric contraction under the print bends the print (the bilayer effect)."""
    names = list(materials.keys())
    pf_idx = np.where(face_mat >= 0)[0]
    used = np.unique(F[pf_idx])
    top = {v: len(V) + k for k, v in enumerate(used)}
    # vertex offset = mean offset of adjacent printed faces
    off_sum = np.zeros(len(V)); cnt = np.zeros(len(V))
    for f in pf_idx:
        o = (face_h[f] + fabric["thickness"]) / 2
        off_sum[F[f]] += o; cnt[F[f]] += 1
    Vt = np.array([[V[v, 0], V[v, 1], off_sum[v] / cnt[v]] for v in used]).reshape(-1, 3)
    Vall = np.vstack([V, Vt])
    PF = np.array([[top[a] for a in F[f]] for f in pf_idx], dtype=int).reshape(-1, 3)
    # Bond = (1) a stiff spring keeping each print vertex at its height above the fabric vertex below,
    # and (2) a "director" term keeping that segment perpendicular to the fabric (no sliding/shear).
    # Together they act like a thin bonded bilayer: the two layers may stretch differently,
    # which is what makes the print bend.
    vert_area = np.zeros(len(V)); edge_area = {}
    for f in pf_idx:
        a = np.linalg.norm(np.cross(V[F[f][1]] - V[F[f][0]], V[F[f][2]] - V[F[f][0]])) / 2
        vert_area[F[f]] += a / 3
        for c in range(3):
            i, j = sorted((int(F[f][c]), int(F[f][(c + 1) % 3])))
            edge_area[(i, j)] = edge_area.get((i, j), 0) + a / 3
    Eb, G = P.BOND_E, P.BOND_E / 3
    sp, dr = [], []
    for v in used:
        o = Vall[top[v], 2]
        sp.append((top[v], int(v), o, Eb * vert_area[v] / o))
    for (i, j), Ae in edge_area.items():
        o = (Vall[top[i], 2] + Vall[top[j], 2]) / 2
        e2 = np.sum((V[j] - V[i]) ** 2)
        dr.append((top[i], top[j], i, j, G * Ae * o / (4 * o ** 2 * e2)))
    return Vall, PF, face_mat[pf_idx], face_h[pf_idx], sp, dr


def contact_radii(V, F, face_mat, face_h, Vall, fabric, mesh_size):
    """Contact radius per vertex: half the local thickness, but at least a fraction of the mesh size."""
    rmin = P.CONTACT_MIN_RADIUS * mesh_size
    r = np.full(len(Vall), max(fabric["thickness"] / 2, rmin))
    nV = len(V)
    # print-layer vertices: half the print height
    hsum = np.zeros(nV); cnt = np.zeros(nV)
    for f in np.where(face_mat >= 0)[0]:
        hsum[F[f]] += face_h[f]; cnt[F[f]] += 1
    used = np.unique(F[face_mat >= 0]) if np.any(face_mat >= 0) else np.array([], int)
    for k, v in enumerate(used):
        r[nV + k] = max(hsum[v] / cnt[v] / 2, rmin)
    return r


def vertex_weights(V, F, face_mat, face_h, Vall, PF, prestretch):
    """Weight (N) carried by each vertex: fabric on the fabric layer, resin on the print layer.

    Areas are measured on the stretched (as-printed) geometry, so the fabric's areal density is divided by
    the stretch area ratio; the resin is deposited at that size."""
    w = np.zeros(len(Vall))
    area = lambda X, G: 0.5 * np.linalg.norm(np.cross(X[G[:, 1]] - X[G[:, 0]], X[G[:, 2]] - X[G[:, 0]]), axis=1)
    rho_f = P.FABRIC_AREAL_DENSITY * 1e-9 / ((1 + prestretch[0]) * (1 + prestretch[1]))  # kg/mm^2 stretched
    a = area(V, F)
    for k in range(3):
        np.add.at(w, F[:, k], rho_f * a / 3 * P.GRAVITY)
    pm = face_mat >= 0
    if len(PF):
        m = P.RESIN_DENSITY * 1e-6 * area(V, F[pm]) * face_h[pm]  # kg
        for k in range(3):
            np.add.at(w, PF[:, k], m / 3 * P.GRAVITY)
    return w


def write_scene(path, V, F, face_mat, face_h, z0, prestretch, fabric, materials, steps, mesh_size=P.MESH_SIZE,
                contact=None, tol_size=None, table=False, hoop_pins=None, hoop=None):
    with open(path, "w") as f:
        f.write(f"prestretch {prestretch[0]} {prestretch[1]}\n")
        f.write(f"fabric {fabric['E']} {fabric['nu']} {fabric['thickness']}\n")
        B = fabric.get("bending", P.FABRIC.get("bending"))
        if B:  # bending rigidity B -> equivalent modulus for the fabric's bending only
            Eb = 12 * (1 - fabric["nu"] ** 2) * B / fabric["thickness"] ** 3
            f.write(f"fabricbend {Eb:.8g}\n")
        for name, m in materials.items():
            f.write(f"material {name} {m['law']} {m['E']} {m['nu']}\n")
        f.write(f"steps {steps * 2 if table else steps}\n")
        f.write(f"kick {0.01 * (tol_size or mesh_size):.5g}\n")
        if table:
            f.write("maxnewton 600\n")  # soft, draping fabric settles slowly
        # "settled" = no vertex has more than this leftover force (N); tiny next to e.g. gravity on the part
        f.write(f"forcetol {P.FORCE_TOL_FRACTION * fabric['E'] * fabric['thickness'] * (tol_size or mesh_size):.6g}\n")
        Vall, PF, pm, ph, sp, dr = two_layer(V, F, face_mat, face_h, fabric, materials)
        f.write(f"vertices {len(Vall)}\n")
        for i, (x, y, z) in enumerate(Vall):
            zz = z + z0[i] if i < len(V) else z + z0[F[0][0]] * 0 + _top_bias(i, V, Vall, z0)
            f.write(f"{x:.6f} {y:.6f} {z:.6f} {zz:.6f}\n")
        f.write(f"faces {len(F)}\n")
        for a, b, c in F:
            f.write(f"{a} {b} {c} -1 0\n")
        f.write(f"printfaces {len(PF)}\n")
        for (a, b, c), m, h in zip(PF, pm, ph):
            f.write(f"{a} {b} {c} {m} {h:.6f}\n")
        f.write(f"springs {len(sp)}\n")
        for i, j, l, k in sp:
            f.write(f"{i} {j} {l:.8f} {k:.8g}\n")
        contact = P.CONTACT if contact is None else contact
        r = contact_radii(V, F, face_mat, face_h, Vall, fabric, mesh_size)
        kappa = P.CONTACT_STIFFNESS * fabric["E"] * fabric["thickness"] * mesh_size / (2 * r.min())
        if contact:
            exclude = max(3 * mesh_size, 3 * r.max())
            f.write(f"contact {kappa:.8g} {exclude:.8g}\n")
        if contact or table:
            f.write(f"radius {len(r)}\n" + "\n".join(f"{x:.6f}" for x in r) + "\n")
        if table:
            w = vertex_weights(V, F, face_mat, face_h, Vall, PF, prestretch)
            f.write(f"table 1 {kappa:.8g} {P.GRAVITY_STEPS}\n")
            # real half-thicknesses against the table: fabric t/2, print layer h/2
            rt = np.full(len(Vall), fabric["thickness"] / 2)
            hs = np.zeros(len(Vall)); hc = np.zeros(len(Vall))
            for f_, h_ in zip(PF, face_h[face_mat >= 0]):
                hs[f_] += h_; hc[f_] += 1
            top = hc > 0
            rt[top] = np.maximum(hs[top] / hc[top] / 2, 0.05)
            f.write(f"tableradius {len(rt)}\n" + "\n".join(f"{x:.6f}" for x in rt) + "\n")
            f.write(f"weight {len(w)}\n" + "\n".join(f"{x:.6e}" for x in w) + "\n")
        if hoop_pins is not None and len(hoop_pins):
            f.write(f"hoop {hoop.get('tension', P.HOOP_TENSION)} {len(hoop_pins)}\n" + " ".join(map(str, hoop_pins)) + "\n")
            if table:
                f.write(f"tablez {-hoop.get('depth', P.HOOP_DEPTH)}\n")
            if hoop.get("push", 0) > 0:
                rr = np.linalg.norm(V[:, :2], axis=1)
                idx = np.where(rr < 0.06 * hoop["diameter"] * (1 + prestretch[0]))[0]
                f.write(f"push {hoop['push']} {len(idx)}\n" + " ".join(map(str, idx)) + "\n")
        f.write(f"directors {len(dr)}\n")
        for ti, tj, i, j, k in dr:
            f.write(f"{ti} {tj} {i} {j} {k:.8g}\n")


def _top_bias(i, V, Vall, z0):
    """Initial bump of a top vertex = bump of the fabric vertex below it."""
    d = np.linalg.norm(V[:, :2] - Vall[i, :2], axis=1)
    return z0[np.argmin(d)]


def read_obj(path):
    V = [list(map(float, l.split()[1:4])) for l in open(path) if l.startswith("v ")]
    return np.array(V)


def run(pattern, prestretch=P.PRESTRETCH, fabric=P.FABRIC, materials=P.MATERIALS,
        mesh_size=P.MESH_SIZE, steps=P.RELEASE_STEPS, bias=P.SYMMETRY_BREAK, workdir=None, verbose=True,
        contact=None, on_progress=None, cancel=None, line_mesh_size=None, table=False, hoop=None):
    """Mesh the pattern, run the solver, return the released shape.

    on_progress(fraction, message) is called as the release proceeds; cancel is a threading.Event."""
    say = on_progress or (lambda f, m: None)
    say(0.0, "Meshing")
    hoop_pins = None
    if hoop:
        pattern = hoop_pattern(pattern, hoop, prestretch)
    V, F, face_mat, face_h = build_mesh(pattern, materials, mesh_size, line_mesh_size)
    if hoop:
        import shapely
        d = shapely.distance(shapely.points(V[:, :2]), pattern["outline"].exterior)
        hoop_pins = np.where(d < min(mesh_size, line_mesh_size or mesh_size) / 20)[0]  # mesher snaps points to a grid of 1/40
        bias = bias * 5  # a clamped sheet needs a clearer nudge to pick the print side
    workdir = workdir or tempfile.mkdtemp()
    os.makedirs(workdir, exist_ok=True)
    scene = os.path.join(workdir, "scene.txt")
    z0 = initial_z(V, bias)
    if hoop:
        z0[hoop_pins] = 0
    write_scene(scene, V, F, face_mat, face_h, z0, prestretch, fabric, materials, steps * 2 if hoop and not table else steps,
                mesh_size=mesh_size, contact=contact, tol_size=line_mesh_size, table=table, hoop_pins=hoop_pins, hoop=hoop)
    Vall0, PF, _, _, _, _ = two_layer(V, F, face_mat, face_h, fabric, materials)
    say(0.02, f"Solving ({len(F)} triangles)")
    t = time.time()
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW on Windows
    try:
        proc = subprocess.Popen([solver_path(), scene, os.path.join(workdir, "result")], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1, creationflags=flags)
    except OSError as e:
        hint = ""
        if sys.platform == "darwin":
            hint = ("\nOn a Mac, open Terminal and run:  xattr -dr com.apple.quarantine "
                    "<path to the FabricShapePredictor folder>  then restart the app.")
        raise RuntimeError(f"Could not start the solver ({e}).{hint}")
    log = []
    for line in proc.stdout:
        log.append(line.rstrip())
        if verbose:
            print(line.rstrip(), flush=True)
        g = re.match(r"gravity (\d+)%", line)
        if g:
            say(0.85 + 0.15 * int(g.group(1)) / 100, f"Settling on the table: gravity {g.group(1)}%")
        m = re.match(r"release (\d+)%", line)
        if m:
            pct = int(m.group(1))
            pct_scaled = pct
            c = re.search(r"contacts (\d+)", line)
            say(0.02 + 0.98 * pct_scaled / 100, f"Released {pct}%" + (f", {c.group(1)} contact points" if c and int(c.group(1)) else ""))
        if cancel is not None and cancel.is_set():
            proc.kill()
            proc.wait()
            raise Cancelled()
    code = proc.wait()
    if code not in (0, 2):
        raise RuntimeError("The solver stopped with an error:\n" + "\n".join(log[-5:]))
    Xall = read_obj(os.path.join(workdir, "result.obj"))
    free_path = os.path.join(workdir, "result_free.obj")
    Xfree = read_obj(free_path) if table and os.path.exists(free_path) else None
    closest, leftover = None, None
    for l in log:
        m = re.search(r"largest leftover force ([0-9.eE+-]+)", l)
        if m:
            leftover = float(m.group(1))
        m = re.search(r"closest approach ([0-9.eE+-]+)", l)
        if m:
            closest = float(m.group(1))
    return dict(V0=V, X=Xall[: len(V)], Xall=Xall, Xall0=Vall0, Xall_free=Xfree, on_table=table, hoop=hoop, F=F, PF=PF, face_mat=face_mat, face_h=face_h,
                converged=code == 0, seconds=time.time() - t, log="\n".join(log), closest=closest, leftover_force=leftover,
                materials=list(materials.keys()), mesh_size=mesh_size)


LINE_DETAIL = {
    "standard": None,   # one mesh size everywhere: fast, lines come out somewhat too stiff
    "accurate": 2.0,    # about this many triangles across an average line
}


def line_mesh_for(pattern, detail, mesh_size):
    """Triangle size along the printed lines for a line-detail setting (None = same as mesh_size)."""
    across = LINE_DETAIL.get(detail)
    if not across:
        return None
    from shapely.ops import unary_union
    g = unary_union([p[0] for p in pattern["prints"]])
    return float(min(mesh_size, max(line_width(g) / across, 0.05)))


def resin_check(res, pattern):
    """How closely the simulated resin footprint matches the design (1.0 = exact)."""
    from shapely.ops import unary_union
    V, F, pm = res["V0"], res["F"], res["face_mat"] >= 0
    A = 0.5 * np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1)
    design = unary_union([p[0] for p in pattern["prints"]]).intersection(pattern["outline"]).area
    return float(A[pm].sum() / max(design, 1e-12))


def hoop_pattern(pattern, hoop, prestretch):
    """Cut the fabric to the piece that ends up inside a hoop of the given diameter (mm).

    In as-printed (stretched) coordinates that piece is an ellipse with semi-axes
    r (1 + stretch) / (1 + tension), centered on hoop["center"] (default: the print's center)."""
    from shapely import affinity
    from shapely.geometry import Point
    from shapely.ops import unary_union
    r = hoop["diameter"] / 2
    t = hoop.get("tension", P.HOOP_TENSION)
    g = unary_union([p[0] for p in pattern["prints"]])
    cx, cy = hoop.get("center") or ((g.bounds[0] + g.bounds[2]) / 2, (g.bounds[1] + g.bounds[3]) / 2)
    ell = affinity.scale(Point(0, 0).buffer(1.0, 64), r * (1 + prestretch[0]) / (1 + t), r * (1 + prestretch[1]) / (1 + t))
    # the solver scales about the origin, so move everything to put the hoop center there
    prints = [(affinity.translate(p[0], -cx, -cy), p[1], (lambda xy, f=p[2]: f(np.asarray(xy) + [cx, cy])) if callable(p[2]) else p[2])
              for p in pattern["prints"]]
    return dict(outline=ell, prints=prints)


def summary(res):
    X = res["X"]
    X = X - X.mean(axis=0)
    ext = X.max(axis=0) - X.min(axis=0)
    ext0 = res["V0"].max(axis=0) - res["V0"].min(axis=0)
    return dict(width_x=ext[0], width_y=ext[1], height_z=ext[2],
                shrink_x=ext[0] / ext0[0], shrink_y=ext[1] / ext0[1])
