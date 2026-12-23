"""Default physical parameters. Units: mm and MPa (N/mm^2).

Every value here is a PLACEHOLDER until it is replaced with a measurement from the lab.
"""

# How far the fabric is stretched before printing, as a fraction (0.5 = stretched to 150%).
PRESTRETCH = (0.5, 0.5)  # (x, y). Lab setup: ~50% both directions.

# Swimsuit-type spandex (nylon/elastane knit).
# Placeholder: ~3 N per cm of width at 50% strain with 0.5 mm thickness -> E ~ 1 MPa.
# Real knits are stiffer in one direction and nonlinear; replace with tensile-test data.
FABRIC = dict(E=1.0, nu=0.3, thickness=0.5,
              # Bending rigidity per unit width (N*mm). Knits bend far more easily than a solid sheet with the
              # same stretch stiffness (that sheet would be ~0.011 N*mm). Placeholder typical of thin knits
              # (Kawabata B ~0.02 gf*cm^2/cm). Measure with a cantilever drape test (ASTM D1388).
              bending=2e-4)

# Print materials (Stratasys PolyJet).
MATERIALS = {
    # Agilus30, Shore ~30A. E estimated from Shore hardness (Gent relation) ~1.1 MPa.
    "agilus": dict(law="neohookean", E=1.1, nu=0.45),
    # Vero rigid photopolymer, E ~ 2-3 GPa per Stratasys data sheets.
    "vero": dict(law="stvk", E=2000.0, nu=0.35),
}

# Bond between print and fabric, modeled as stiff springs through the thickness.
# Treated as a perfect bond: BOND_E only needs to be much stiffer than the fabric.
# (Capping it below Vero's modulus keeps the solver fast without changing results; see README.)
BOND_E = 300.0

# Gravity and table (used when the part is laid on a table after release). Placeholders.
FABRIC_AREAL_DENSITY = 200.0   # g/m^2 of the relaxed fabric (swimsuit spandex is typically 180-220)
RESIN_DENSITY = 1.15           # g/cm^3 (Agilus30 ~1.15, Vero ~1.17)
GRAVITY = 9.81                 # m/s^2
GRAVITY_STEPS = 4              # gravity is switched on in this many steps

# Self-contact: keeps the sheet from passing through itself.
CONTACT = True
CONTACT_STIFFNESS = 1.0   # multiplier on the repulsion strength (rarely needs changing)
CONTACT_MIN_RADIUS = 0.35 # contact radius is at least this fraction of the mesh size, so the sheet
                          # cannot slip between sample points; at coarse meshes the sheet acts a bit thicker

# Solver settings
FORCE_TOL_FRACTION = 1e-3  # a step counts as settled when every leftover force < this x (fabric E * t * mesh size)
RELEASE_STEPS = 8       # release the stretch gradually in this many steps
MESH_SIZE = 1.5         # target triangle edge length in mm (smaller = slower, more accurate)
SYMMETRY_BREAK = 0.1    # mm; tiny initial bulge toward the print side (see README)

# Hoop mount (embroidery hoop): the fabric edge is clamped on a circle.
HOOP_TENSION = 0.0   # extra stretch of the fabric in the hoop (0 = mounted relaxed, 0.05 = 5% taut)
HOOP_DEPTH = 10.0    # mm from the fabric down to the table the hoop sits on
