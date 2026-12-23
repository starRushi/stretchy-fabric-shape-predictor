"""Build a stand-alone Fabric Shape Predictor app for the current computer (Windows, macOS or Linux).

usage: python packaging/build_app.py
Needs: Python 3.9+, CMake, a C++ compiler (MinGW-w64 on Windows, Xcode command line tools on macOS),
and `pip install pyinstaller numpy shapely triangle`.
Output: dist/FabricShapePredictor/ (folder) and dist/FabricShapePredictor-<os>.zip
"""
import os
import platform
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BUILD = os.path.join(ROOT, "solver", "build-release")
WIN = os.name == "nt"
EXE = "release_sim.exe" if WIN else "release_sim"


def run(cmd):
    print("+", " ".join(cmd), flush=True)
    subprocess.check_call(cmd, cwd=ROOT)


def build_solver():
    cfg = ["cmake", "-S", "solver", "-B", BUILD, "-DCMAKE_BUILD_TYPE=Release"]
    if WIN:
        cfg += ["-G", "MinGW Makefiles"]
    if platform.system() == "Darwin":
        cfg += ["-DCMAKE_OSX_DEPLOYMENT_TARGET=11.0"]
    run(cfg)
    run(["cmake", "--build", BUILD, "--target", "release_sim", "--config", "Release", "-j", "4"])
    for c in (os.path.join(BUILD, EXE), os.path.join(BUILD, "Release", EXE)):
        if os.path.isfile(c):
            return c
    raise SystemExit("solver build failed")


def main():
    solver = build_solver()
    sep = ";" if WIN else ":"
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--console",
         "--name", "FabricShapePredictor", "--paths", ROOT,
         "--add-data", f"{os.path.join(ROOT, 'app', 'static')}{sep}app/static",
         "--add-binary", f"{solver}{sep}solver",
         "--collect-all", "triangle", "--collect-all", "shapely",
         *sum((["--exclude-module", m] for m in ("matplotlib", "scipy", "pandas", "PIL", "lxml", "tkinter",
                                                  "IPython", "playwright", "pytest", "kiwisolver")), []),
         os.path.join(ROOT, "app", "server.py")])
    dist = os.path.join(ROOT, "dist", "FabricShapePredictor")
    shutil.copy(os.path.join(ROOT, "packaging", "HOW_TO_RUN.txt"), dist)
    tag = {"Windows": "windows", "Darwin": "mac-" + platform.machine(), "Linux": "linux"}[platform.system()]
    archive = shutil.make_archive(os.path.join(ROOT, "dist", f"FabricShapePredictor-{tag}"), "zip",
                                  os.path.join(ROOT, "dist"), "FabricShapePredictor")
    print("built", archive)


if __name__ == "__main__":
    main()
