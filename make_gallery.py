"""Combine the 3/4-view panels of all test results into one overview image (results/gallery.png)."""
import csv
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

rows = list(csv.DictReader(open("results/summary.csv")))
n = len(rows)
cols = 4
fig, axes = plt.subplots((n + cols - 1) // cols, cols, figsize=(16, 3.3 * ((n + cols - 1) // cols) + 0.6), dpi=100)
for ax, r in zip(axes.flat, rows):
    im = Image.open(os.path.join("results", r["case"] + ".png"))
    w, h = im.size
    ax.imshow(im.crop((0, int(0.14 * h), int(0.33 * w), h)).resize((380, 400)), extent=(0, 380, 0, 400))
    ax.imshow(im.crop((int(0.36 * w), int(0.12 * h), int(0.66 * w), int(0.92 * h))).resize((420, 400)),
              extent=(390, 810, 0, 400))
    ax.set_xlim(0, 810); ax.set_ylim(0, 400); ax.axis("off")
    flag = "" if r["converged"] == "True" else "  (did not fully converge)"
    ax.set_title(f"{r['case'].replace('_', '  ')}{flag}\nreleased {float(r['width_x']):.0f} x {float(r['width_y']):.0f} mm, "
                 f"height {float(r['height_z']):.0f} mm", fontsize=10)
for ax in list(axes.flat)[n:]:
    ax.axis("off")
fig.suptitle("Printed pattern (left) and predicted released shape (right). 100 mm fabric, 50% x 50% pre-stretch, "
             "placeholder materials", fontsize=12)
fig.tight_layout()
fig.savefig("results/gallery.png")
