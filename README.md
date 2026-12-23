# Fabric Shape Predictor

Predicts the 3D shape a piece of pre-stretched fabric takes when it is released after resin is printed on it
(Stratasys J850 TechStyle, Agilus30 or Vero on spandex). Import the STL of the print, set the stretch, and see
the released shape in 3D. **Every material value is a placeholder** until it is replaced with lab measurements.

## The app (Windows and Mac)

Download the zip for your computer from the GitHub Actions build (or a Release), unzip it, and run
`FabricShapePredictor`. `HOW_TO_RUN.txt` inside the zip has the step-by-step, including the one-time
"right-click > Open" on Macs. The app runs entirely on your computer and opens in your browser.

* **Input:** STL of the resin only, in as-printed position (fabric stretched on the bed), mm, Z up.
  The lowest point of the part is taken as the fabric surface. Up axis and units can be changed in the app.
* **Line detail:** *Standard* uses one triangle size everywhere. It is fast, but thin lines end up about one
  triangle wide, which makes them act too stiff. *Line-accurate* uses small triangles along and inside the
  lines (about two across an average line) and larger ones in open fabric. It is slower (about 2.5x the
  triangles) but much closer to the real line stiffness. The result panel shows how closely the simulated
  resin area matches the design.
* **Rest on a table (gravity):** the fabric is released while lying on the print bed, as in the lab: the table
  and the part's weight are on from the start, and the fabric only lifts where the resin pushes it up. The table
  pushes back like the self-contact does, so nothing passes through it (no friction). Weights come from the
  fabric's weight per area (default 200 g/m²) and resin density (default 1.15 g/cm³). Use a wide fabric margin
  (about half the print's width) so the surrounding fabric can lie flat like your sheet. Runs take noticeably
  longer, because soft draping fabric settles slowly.
* **Clamped in a hoop** (Fabric piece > "Clamped in a hoop"): the fabric's edge is held on a circle of the
  hoop's inner diameter, as in an embroidery hoop. The piece of fabric that ends up inside the hoop is worked
  out from the stretch and the "fabric tension in hoop" (how much the fabric is still stretched once mounted;
  0% = relaxed). Lines cannot shorten the way the fabric does, so their extra length buckles out of plane.
  Taut fabric (20-30%) gives smooth shapes and solves much faster than slack fabric.
  `run_hoop.py` runs The Jelly this way; `render_hoop.py` draws it from the photo angles.
* **Stability check:** when the solver finds a balanced shape it checks that it is also stable, and if not
  (for example a flat sheet under compression) gives it a tiny smooth random nudge and continues.
* **Fabric bending** is its own setting (default 0.0002 N·mm per mm of width, typical of thin knits). Knits bend
  far more easily than a solid sheet of the same stretch stiffness would (about 0.011 N·mm), which is what let
  fabric "stand up" in earlier versions. Measure it with a cantilever drape test (ASTM D1388).
* **Settings:** stretch in X and Y, fabric piece (print area + margin, or a fixed size), fabric stiffness and
  thickness, resin material (Agilus30, Vero, or a custom stiffness), quality, and self-overlap prevention.
* **Output:** pattern view (where resin lands and how thick it is), rotatable 3D result with a printed/released
  toggle, released size, and STL/OBJ download of the predicted shape.

How the STL is read (`fabricsim/stl_import.py`): upward-facing triangles are projected onto the fabric plane and
merged into the resin footprint; resin height at any point is read from the top surface. Varying heights
(ramps, steps) are kept triangle by triangle.

### Building the apps

`.github/workflows/build.yml` builds and tests the app on GitHub's Windows, Apple Silicon Mac and Intel Mac
machines on every push to `main`, and attaches the zips to the run. Pushing a tag such as `v1.0` publishes them
as a Release. To build by hand on one computer: install CMake, a C++ compiler (MinGW-w64 on Windows, Xcode
command line tools on Mac) and `pip install pyinstaller numpy shapely triangle`, then run
`python packaging/build_app.py`. `python packaging/smoke_test.py <app> examples/spokes_1.5mm.stl` checks a build.

Running from source instead: build the solver (below), then `python app/server.py`.

Sample STLs are in `examples/` (`python tools/make_sample_stls.py` regenerates them).

## How it works

1. **Pattern → mesh.** A print pattern (shapes in mm, in the stretched, as-printed coordinates) is meshed
   into triangles whose edges follow the print outlines. Each triangle is labeled bare fabric or print
   (material + print height).
2. **Physics model** (C++, built on [fabsim](https://github.com/DavidJourdan/fabsim) by David Jourdan, MPL-2.0):
   * **Fabric layer**: a neo-Hookean membrane over the whole piece. Its rest shape is the printed shape shrunk
     by the pre-stretch, so releasing the frame makes it contract. Plus a small bending stiffness.
   * **Print layer**: a second sheet of triangles on top of the printed regions, with its own membrane and
     bending stiffness (Agilus: neo-Hookean, Vero: Saint-Venant-Kirchhoff), thickness = print height. The print
     is deposited unstrained, so its rest shape is the printed shape.
   * **Bond** (perfect bond assumed): each print vertex is held at a fixed height above the fabric vertex
     below it, and the layers are not allowed to slide past each other. They are still free to stretch by
     different amounts, exactly like a thin bonded bilayer. Because the print sits above the fabric, fabric
     contraction under a line bends the line. This is the bilayer effect that makes stripes curl.
   * **Bending calibration**: fabsim's discrete-shell hinges come out about 3.5x stiffer than plate theory on
     these meshes. The solver measures that factor on each mesh at startup and divides it out.
3. **Self-contact** (on by default): the sheet is sampled with points at every vertex and triangle center, each
   with a radius of half the local thickness (at least 35% of the triangle size). Points from parts of the sheet
   that started far apart repel with a barrier that grows without limit as they touch (the approach of
   Incremental Potential Contact), and every solver step is limited so no two points can jump through each other.
   The log reports the number of touching points and the closest approach.
4. **Solver**: the stretch is released in steps (default 8). Each step is solved for static equilibrium with
   Newton's method (exact Hessians from fabsim, checked against finite differences). A step counts as settled
   when no vertex has more than a tiny leftover force (0.1% of fabric stiffness × thickness × triangle size,
   about 1 mN at default settings).
5. **Output**: the released mesh (`.obj`), a picture (pattern + two 3D views), and a summary of the released size.

## Checks done so far

* Gradients and Hessians of every energy term match finite differences (`SIM_FDCHECK=1`).
* **Bilayer validation** (`python3 bilayer_check.py`): a 60 x 6 mm strip fully covered in Vero curls to within
  about 25% of the classic Timoshenko bilayer formula, across print heights 0.2 to 1.0 mm. The remaining gap is
  expected: the formula uses a linear fabric, the model a neo-Hookean one.
* **Mesh independence**: curl radius changes by under ~5% between 2 mm and 0.5 mm triangles.
* **Bond independence**: results do not change when the bond stiffness is raised 10x.
* **Trends** (`python3 trend_check.py`, Vero stripes, curl radius in mm):

  | Vero line height | 25% stretch | 50% stretch |
  |---|---|---|
  | 0.2 mm | 11 | 7 |
  | 0.3 mm | 20 | 13 |
  | 0.5 mm | 82 | 50 |
  | 1.0 mm | 597 | 400 |

  More pre-stretch curls tighter; taller lines curl much less (bending stiffness grows with height cubed).

## Running it

```bash
# one-time setup: CMake, a C++ compiler and Eigen (brew install eigen / apt install libeigen3-dev)
pip install numpy matplotlib shapely triangle
cmake -S solver -B solver/build -DCMAKE_BUILD_TYPE=Release && cmake --build solver/build -j

# the standard test set (stripes, rings, grid, spokes in Vero and Agilus), ~15 min
python3 run_tests.py --mesh 2.5          # results/ : pictures, .obj files, summary.csv
python3 bilayer_check.py                 # validation against the bilayer formula
python3 trend_check.py                   # curl vs. line height and pre-stretch
```

From Python:

```python
from fabricsim import patterns, simulate, render
pat = patterns.stripes(size=100, width=3, spacing=10, height=0.3, material="vero")
res = simulate.run(pat, mesh_size=2.0, workdir="runs/my_test")
print(simulate.summary(res))
render.render(res, "my test", "runs/my_test.png")
```

New patterns: any shapely polygons in mm, listed as `(geometry, material, height)`; see `fabricsim/patterns.py`.
Importing SVG/DXF designs is the next feature to add.

## Parameters (`fabricsim/params.py`) — all placeholders

| What | Value now | Where it came from | How to measure it |
|---|---|---|---|
| Pre-stretch | 50% × 50% | lab setup | known |
| Fabric stiffness E | 1.0 MPa | guess for swimsuit spandex (~3 N/cm at 50%) | tensile test, both directions |
| Fabric thickness | 0.5 mm | guess | calipers |
| Agilus30 E | 1.1 MPa | estimated from Shore 30A | bend or tensile test of a printed strip |
| Vero E | 2000 MPa | Stratasys data sheet range | data sheet is probably fine |
| Bond stiffness | 300 MPa | numerical choice (perfect bond); results unchanged at 10x | — |
| Mesh size | 2–2.5 mm | speed vs. accuracy | — |

## Test results (`results/gallery.png`, `results/summary.csv`)

100 mm piece, 50% x 50% pre-stretch, Vero lines 0.3 mm tall, Agilus lines 3 mm tall, 3 mm wide.

* Stripes roll into tubes along the line direction (Vero tighter than Agilus at these heights).
* Grids roll up in one direction; spokes curl individually around a sunken center.
* Rings fold over on themselves; with self-contact on, the folds stack instead of passing through each other.
* All eight cases settle fully with self-contact on (1.5 to 5 minutes each at this mesh size).

## Known limitations

* **Contact is approximate.** Contact is between sample points, so at coarse quality the sheet behaves slightly
  thicker than it is, and there is no friction between touching layers.
* **Fabric is treated as equally stretchy in every direction** (fine for the lab's fabrics), with a neo-Hookean law.
* **No time effects.** Agilus creeps and recovers slowly; this predicts the fully settled shape only.
* **Table has no friction**, and the part is set down without being dropped or pressed.
* **Buckling choices.** When a pattern can buckle into several shapes, the solver picks one. A tiny initial
  bulge toward the print side (`SYMMETRY_BREAK`) is used to break ties; real prints may pick another.
* **Perfect bond** between print and fabric, as agreed.

## Next steps

1. Lab measurements to replace the placeholders (fabric tensile test both directions; bend test of printed
   Agilus and Vero strips at 2–3 heights).
2. 5–10 calibration prints (stripes, rings at a few heights), photographed after release with a ruler.
3. Compare predictions with those prints and tune the placeholders.

## Credits

Physics models from fabsim (© David Jourdan, MPL-2.0, unmodified in `vendor/fabsim`). Eigen (MPL-2.0, installed at build time) and three.js for the 3D viewer (MIT, `app/static/vendor`). Contact barrier after
Li et al., *Incremental Potential Contact* (SIGGRAPH 2020). Approach follows
Jourdan et al., *Simulation of printed-on-fabric assemblies* (SCF 2022) and related work.
