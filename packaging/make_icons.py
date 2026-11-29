"""Draw the nmrproc app icon and write it in the formats the installers need.

Run from the repository root:  python packaging/make_icons.py
Writes packaging/icons/nmrproc.{png,ico,icns} and the window icon used by the app.
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyBboxPatch
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SIZE = 1024


def lorentz(x, centre, width, height):
    return height / (1 + ((x - centre) / width) ** 2)


def draw(path: Path) -> None:
    fig = plt.figure(figsize=(1, 1), dpi=SIZE)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    # macOS-style margin: the rounded square fills ~80% of the canvas
    ax.add_patch(FancyBboxPatch((0.1, 0.1), 0.8, 0.8, boxstyle="round,pad=0,rounding_size=0.18",
                                facecolor="#1f5f99", edgecolor="none"))
    x = np.linspace(0.17, 0.83, 2000)
    w = 0.008
    y = (lorentz(x, 0.30, w, 0.40) + lorentz(x, 0.345, w, 0.40)            # doublet
         + lorentz(x, 0.56, w, 0.22) + lorentz(x, 0.60, w, 0.44)            # triplet
         + lorentz(x, 0.64, w, 0.22) + lorentz(x, 0.76, w * 1.4, 0.15))     # small singlet
    ax.plot(x, 0.25 + y, color="white", linewidth=2.0, solid_capstyle="round",
            solid_joinstyle="round")
    fig.savefig(path, transparent=True)
    plt.close(fig)


def main() -> None:
    icons = ROOT / "packaging" / "icons"
    icons.mkdir(parents=True, exist_ok=True)
    png = icons / "nmrproc.png"
    draw(png)
    image = Image.open(png).convert("RGBA")
    image.save(icons / "nmrproc.ico",
               sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    image.save(icons / "nmrproc.icns")
    window_icon = ROOT / "src" / "nmrproc" / "gui" / "resources" / "nmrproc.png"
    image.resize((256, 256), Image.LANCZOS).save(window_icon)
    print("icons written to", icons)


if __name__ == "__main__":
    main()
