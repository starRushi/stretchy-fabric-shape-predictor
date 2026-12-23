"""End-to-end check of a built app: start it, import a sample STL, run a quick simulation, check the result.

usage: python packaging/smoke_test.py dist/FabricShapePredictor/FabricShapePredictor[.exe] examples/stripes_1mm.stl
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

exe, stl = sys.argv[1], sys.argv[2]
port = "8799"
env = dict(os.environ, FABRICSIM_NO_BROWSER="1", FABRICSIM_PORT=port)
proc = subprocess.Popen([exe], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
base = f"http://127.0.0.1:{port}"


def call(path, data=None, raw=False):
    req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read()
    return body if raw else json.loads(body)


try:
    for _ in range(120):  # wait for the server to come up
        try:
            call("/api/defaults")
            break
        except Exception:
            time.sleep(1)
    else:
        raise SystemExit("server did not start")
    page = call("/", raw=True)
    assert b"Fabric Shape Predictor" in page, "page did not load"
    assert len(call("/static/vendor/three.module.min.js", raw=True)) > 100000, "3D viewer library missing"
    imp = call("/api/import?up=z&units=mm", open(stl, "rb").read())
    print("imported:", imp["info"])
    job = call("/api/run", json.dumps({"model": imp["model"], "name": "smoke",
                                       "settings": {"quality": "preview", "stretch_x": 50, "stretch_y": 50}}).encode())["job"]
    t0 = time.time()
    while True:
        st = call(f"/api/job/{job}")
        if st["state"] != "running":
            break
        if time.time() - t0 > 1500:
            raise SystemExit("simulation timed out")
        time.sleep(2)
    print("job:", st["state"], st["message"], st["summary"])
    assert st["state"] == "done", st["message"]
    s = st["summary"]
    assert s["released_x"] < s["printed_x"], "fabric should shrink when released"
    mesh = call(f"/api/job/{job}/mesh")
    assert len(mesh["fabric_faces"]) > 0 and len(mesh["print_faces"]) > 0
    assert len(call(f"/api/job/{job}/result.stl", raw=True)) > 1000
    print("SMOKE TEST PASSED")
finally:
    proc.kill()
    out = proc.communicate()[0]
    if "Traceback" in (out or ""):
        print(out)
